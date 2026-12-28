"""Weekly Evidently drift report (cahier des charges, section 11).

Compares the training data (reference) with this week's messages (current):
text length, words, channel, language, amounts, predicted category and level.
Writes:
  monitoring/reports/drift_report.html   the Evidently report (open in a browser)
  monitoring/reports/drift_status.json   read by ml-inference-service -> Prometheus
                                         -> Grafana alert "Dérive détectée"
An alert asks for a *human* decision to retrain; nothing is retrained automatically.

Usage
  # real week, through the API (admin account):
  python monitoring/drift.py --api http://localhost:8000 --email admin@social-inbox.local --password admin123
  # simulated drift for the demo (scenario 6): a wave of English crypto-fraud messages
  python monitoring/drift.py --simulate
"""

import argparse
import json
import os
import random
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "libs" / "common"))

from common.risk_rules import amounts  # noqa: E402
from common.text import detect_language  # noqa: E402

REPORTS = Path(os.environ.get("MONITORING_REPORTS_DIR", ROOT / "monitoring" / "reports"))
IMPORTANCE = {"faible": "low", "moyen": "medium", "élevé": "high", "critique": "critical"}
DRIFT_SHARE = 0.5  # drift if at least half of the features drifted
PREDICTIONS = {"spam_label": "predicted_spam", "importance": "predicted_importance", "category": "predicted_category"}


def features(df: pd.DataFrame) -> pd.DataFrame:
    """Turn raw messages into the columns Evidently compares."""
    return pd.DataFrame(
        {
            "text_length": df["text"].str.len(),
            "word_count": df["text"].str.split().str.len(),
            "has_amount": df["text"].map(lambda t: bool(amounts(t))).astype(int),
            "has_link": df["text"].str.contains(r"https?://|bit\.ly|www\.", regex=True).astype(int),
            "language": df["text"].map(detect_language),
            "channel": df["channel"],
            "category": df["category"],
            "importance": df["importance"],
        }
    )


def reference_data() -> pd.DataFrame:
    df = pd.read_csv(ROOT / "data" / "prepared" / "train.csv", dtype=str)
    df = df[df["spam_label"] == "ham"]
    return features(df)


def current_from_api(api: str, email: str, password: str, days: int) -> list[dict]:
    import httpx

    with httpx.Client(base_url=api, timeout=30) as client:
        login = client.post("/api/v1/auth/login", json={"email": email, "password": password}).raise_for_status()
        token = login.json()["accessToken"]
        response = client.get("/api/v1/ops/export", params={"days": days}, headers={"Authorization": f"Bearer {token}"})
        return response.raise_for_status().json()


def evaluated_labels(rows: list[dict]) -> dict:
    """Score only adjudicated fields, grouped by their original prediction source and model version."""
    from sklearn.metrics import accuracy_score, f1_score

    groups: dict[tuple[str, str, str], list[tuple[str, str]]] = {}
    for row in rows:
        for field, column in PREDICTIONS.items():
            truth, prediction = row["corrections"].get(field), row.get(column)
            if not truth or not prediction:
                continue
            if field == "spam_label" and prediction in ("clean", "newsletter"):
                prediction = "ham"
            key = (row.get("model_version") or "unknown", row.get("prediction_source", "workflow"), field)
            groups.setdefault(key, []).append((truth, prediction))

    scores = []
    model_recall = []
    for (version, source, field), pairs in sorted(groups.items()):
        truth, predictions = zip(*pairs, strict=True)
        critical = [prediction for actual, prediction in pairs if field == "importance" and actual == "critical"]
        recall = critical.count("critical") / len(critical) if critical else None
        if source == "model" and recall is not None:
            model_recall.append(recall)
        scores.append(
            {
                "model_version": version,
                "prediction_source": source,
                "field": field,
                "labelled_rows": len(pairs),
                "accuracy": round(accuracy_score(truth, predictions), 4),
                "macro_f1": round(f1_score(truth, predictions, average="macro", zero_division=0), 4),
                "critical_labels": len(critical),
                "critical_recall": recall,
            }
        )
    return {"messages_in_window": len(rows), "scores": scores, "critical_recall": min(model_recall, default=None)}


def write_status(path: Path, status: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        tmp_path = Path(directory) / path.name
        tmp_path.write_text(json.dumps(status, indent=2), encoding="utf-8")
        tmp_path.replace(path)


def simulated_current(n: int = 300) -> pd.DataFrame:
    """A new kind of fraud in another language arrives: the data no longer looks like training."""
    rng = random.Random(7)
    texts = [
        "URGENT: your parcel is held at customs, pay the {a} USD fee with crypto at https://pay-{c}.xyz",
        "Investment opportunity: double your bitcoin in 24h, send {a} USDT to wallet {c}",
        "Your Amazon account is locked, login at http://amaz0n-{c}.top to restore access",
    ]
    rows = []
    for _ in range(n):
        t = rng.choice(texts).format(a=rng.randint(10, 900), c=rng.randint(100, 999))
        rows.append(
            {"text": t, "channel": rng.choice(["whatsapp", "telegram"]), "category": "question", "importance": "low"}
        )
    return features(pd.DataFrame(rows))


def column_drifted(metric_name: str, value) -> bool:
    """Evidently picks a p-value test (small samples) or a distance (large samples)."""
    if not metric_name.startswith("ValueDrift"):
        return False
    value = float(value)
    threshold = float(re.search(r"threshold=([0-9.]+)", metric_name).group(1))
    return value < threshold if "p_value" in metric_name else value >= threshold


def run(reference: pd.DataFrame, current: pd.DataFrame, out_dir: Path = REPORTS) -> dict:
    from evidently import DataDefinition, Dataset, Report
    from evidently.presets import DataDriftPreset

    reference = reference.copy()
    reference["importance"] = reference["importance"].map(lambda v: IMPORTANCE.get(v, v))
    definition = DataDefinition(
        numerical_columns=["text_length", "word_count", "has_amount", "has_link"],
        categorical_columns=["language", "channel", "category", "importance"],
    )
    snapshot = Report([DataDriftPreset(drift_share=DRIFT_SHARE)]).run(
        Dataset.from_pandas(current, data_definition=definition),
        Dataset.from_pandas(reference, data_definition=definition),
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    snapshot.save_html(str(out_dir / "drift_report.html"))

    summary = next(m for m in snapshot.dict()["metrics"] if m["metric_name"].startswith("DriftedColumnsCount"))
    share = float(summary["value"]["share"])
    drifted = [
        re.search(r"column=([^,]+)", m["metric_name"]).group(1)
        for m in snapshot.dict()["metrics"]
        if column_drifted(m["metric_name"], m["value"])
    ]
    status = {
        "generated_at": datetime.now(UTC).isoformat(),
        "drift_detected": share >= DRIFT_SHARE,
        "drift_share": round(share, 3),
        "drifted_columns": drifted,
        "reference_rows": len(reference),
        "current_rows": len(current),
    }
    write_status(out_dir / "drift_status.json", status)
    return status


def run_weekly(api: str, email: str, password: str, days: int = 7, out_dir: Path = REPORTS) -> dict:
    rows = current_from_api(api, email, password, days)
    quality = {"generated_at": datetime.now(UTC).isoformat(), "days": days, **evaluated_labels(rows)}
    write_status(out_dir / "quality_status.json", quality)
    if not rows:
        status = {"generated_at": quality["generated_at"], "drift_detected": False, "drift_share": 0, "current_rows": 0}
        write_status(out_dir / "drift_status.json", status)
        return status
    current = pd.DataFrame(rows).rename(
        columns={"predicted_category": "category", "predicted_importance": "importance"}
    )
    return run(reference_data(), features(current), out_dir)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulate", action="store_true")
    parser.add_argument("--api", default=os.getenv("MONITORING_API_URL", "http://localhost:8000"))
    parser.add_argument("--email", default=os.getenv("SEED_ADMIN_EMAIL", "admin@social-inbox.local"))
    parser.add_argument("--password", default=os.getenv("SEED_ADMIN_PASSWORD", "admin123"))
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()

    status = (
        run(reference_data(), simulated_current())
        if args.simulate
        else run_weekly(args.api, args.email, args.password, args.days)
    )
    print(json.dumps(status, indent=2))
    if status["current_rows"]:
        print(f"Report: {REPORTS / 'drift_report.html'}")
    if status["drift_detected"]:
        print("DRIFT DETECTED -> decide whether to retrain (dvc repro, then ml.promote).")


if __name__ == "__main__":
    main()
