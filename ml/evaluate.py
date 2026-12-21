"""Measure the candidate models on the test set against the promotion thresholds.
DVC stage `evaluate`; writes metrics/metrics.json (read by `dvc metrics show`
and by promote.py).

Thresholds (cahier des charges, section 08):
  M1  spam false positives < 1 %  and  phishing recall >= 95 %
  M2  recall of high + critical >= 99 %  (with the hard rules, as in production)
  M3  category macro-F1 >= 0.85
Each model must also beat its rule-based baseline.

    python -m ml.evaluate data/prepared models/candidate metrics/metrics.json
"""

import json
import os
import sys
from pathlib import Path

import joblib
import mlflow
import pandas as pd
from common.baselines import category_baseline, importance_baseline, spam_baseline
from common.risk_rules import DEFAULT_RULES, final_risk
from sklearn.metrics import f1_score, recall_score

THRESHOLDS = {
    "spam_false_positive_rate": ("<", 0.01),
    "phishing_recall": (">=", 0.95),
    "high_critical_recall": (">=", 0.99),
    "category_macro_f1": (">=", 0.85),
}


def spam_metrics(y_true: pd.Series, y_pred) -> dict:
    y_pred = pd.Series(list(y_pred), index=y_true.index)
    ham = y_true == "ham"
    fp_rate = float((y_pred[ham] != "ham").mean()) if ham.any() else 0.0
    phish = y_true == "phishing"
    phish_recall = float((y_pred[phish] == "phishing").mean()) if phish.any() else 1.0
    return {"spam_false_positive_rate": round(fp_rate, 4), "phishing_recall": round(phish_recall, 4)}


def high_critical_recall(texts: pd.Series, y_true: pd.Series, levels, confidences) -> float:
    """Recall on high+critical after applying the hard rules (production logic)."""
    important = y_true.isin(["high", "critical"])
    if not important.any():
        return 1.0
    hits = 0
    for text, level, conf, is_imp in zip(texts, levels, confidences, important, strict=True):
        if is_imp:
            decided = final_risk(text, level, conf, DEFAULT_RULES).level
            hits += decided.value in ("high", "critical")
    return round(hits / int(important.sum()), 4)


def check(value: float, rule: tuple[str, float]) -> bool:
    op, limit = rule
    return value < limit if op == "<" else value >= limit


def main() -> None:
    data_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "data/prepared")
    model_dir = Path(sys.argv[2] if len(sys.argv) > 2 else "models/candidate")
    out = Path(sys.argv[3] if len(sys.argv) > 3 else "metrics/metrics.json")
    out.parent.mkdir(parents=True, exist_ok=True)

    test = pd.read_csv(data_dir / "test.csv", dtype=str)
    ham = test[test["spam_label"] == "ham"]
    spam_m = joblib.load(model_dir / "spam.joblib")
    imp_m = joblib.load(model_dir / "importance.joblib")
    cat_m = joblib.load(model_dir / "category.joblib")

    values = spam_metrics(test["spam_label"], spam_m.predict(test["text"]))
    proba = imp_m.predict_proba(ham["text"])
    levels = imp_m.classes_[proba.argmax(axis=1)]
    values["high_critical_recall"] = high_critical_recall(ham["text"], ham["importance"], levels, proba.max(axis=1))
    values["category_macro_f1"] = round(f1_score(ham["category"], cat_m.predict(ham["text"]), average="macro"), 4)

    # Baselines on the same test set
    baseline = spam_metrics(test["spam_label"], [spam_baseline(t) for t in test["text"]])
    base_imp = [importance_baseline(t) for t in ham["text"]]
    baseline["high_critical_recall"] = round(
        recall_score(
            ham["importance"].isin(["high", "critical"]), pd.Series(base_imp).isin(["high", "critical"]).values
        ),
        4,
    )
    baseline["category_macro_f1"] = round(
        f1_score(ham["category"], [category_baseline(t) for t in ham["text"]], average="macro"), 4
    )

    passed = {k: check(values[k], THRESHOLDS[k]) for k in THRESHOLDS}
    beats = {
        "spam": values["phishing_recall"] >= baseline["phishing_recall"]
        and values["spam_false_positive_rate"] <= max(baseline["spam_false_positive_rate"], 0.01),
        "importance": values["high_critical_recall"] >= baseline["high_critical_recall"],
        "category": values["category_macro_f1"] > baseline["category_macro_f1"],
    }
    report = {
        "values": values,
        "baseline": baseline,
        "thresholds": {k: f"{op} {lim}" for k, (op, lim) in THRESHOLDS.items()},
        "passed": passed,
        "beats_baseline": beats,
        "all_passed": all(passed.values()) and all(beats.values()),
        "test_rows": len(test),
    }
    out.write_text(json.dumps(report, indent=2))

    meta_path = model_dir / "meta.json"
    if meta_path.exists():  # attach the test metrics to the training run
        run_id = json.loads(meta_path.read_text())["run_id"]
        mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
        with mlflow.start_run(run_id=run_id):
            mlflow.log_metrics({f"test_{k}": v for k, v in values.items()})
            mlflow.set_tag("promotion_thresholds_passed", str(report["all_passed"]))

    print(json.dumps({"values": values, "passed": passed, "all_passed": report["all_passed"]}, indent=2))


if __name__ == "__main__":
    main()
