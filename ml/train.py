"""Train M1 (spam), M2 (importance), M3 (category). DVC stage `train`.

For each model: TF-IDF + logistic regression, compared on the validation set
with its rule-based baseline (and Naive Bayes for M1). Everything is logged in
one MLflow run: parameters, metrics, classification reports, the models.
The models are also saved in models/candidate/ for the `evaluate` stage.

A trained model is only a *candidate*: promotion is a separate, explicit step
(ml/promote.py).

    python -m ml.train data/prepared models/candidate
"""

import json
import os
import sys
from pathlib import Path

import joblib
import mlflow
import mlflow.sklearn
import pandas as pd
from common.baselines import category_baseline, importance_baseline, spam_baseline
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score

from ml.models import TARGETS, logreg_pipeline, naive_bayes_pipeline

BASELINES = {"spam": spam_baseline, "importance": importance_baseline, "category": category_baseline}
EXPERIMENT = "social-inbox"


def rows_for(df: pd.DataFrame, target: str) -> pd.DataFrame:
    return df[df["spam_label"] == "ham"] if TARGETS[target]["ham_only"] else df


def scores(y_true, y_pred) -> dict:
    return {
        "accuracy": round(accuracy_score(y_true, y_pred), 4),
        "macro_f1": round(f1_score(y_true, y_pred, average="macro"), 4),
    }


def main() -> None:
    data_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "data/prepared")
    out_dir = Path(sys.argv[2] if len(sys.argv) > 2 else "models/candidate")
    out_dir.mkdir(parents=True, exist_ok=True)
    train = pd.read_csv(data_dir / "train.csv", dtype=str)
    val = pd.read_csv(data_dir / "val.csv", dtype=str)

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    mlflow.set_experiment(EXPERIMENT)
    meta = {"models": {}}

    with mlflow.start_run(run_name="train-m1-m2-m3") as run:
        mlflow.log_params(
            {
                "vectorizer": "tfidf words(1,2)+chars(3,5)",
                "classifier": "logreg C=5",
                "train_rows": len(train),
                "val_rows": len(val),
            }
        )
        for target, cfg in TARGETS.items():
            tr, va = rows_for(train, target), rows_for(val, target)
            col = cfg["column"]

            model = logreg_pipeline().fit(tr["text"], tr[col])
            pred = model.predict(va["text"])
            base_pred = [BASELINES[target](t) for t in va["text"]]

            m, b = scores(va[col], pred), scores(va[col], base_pred)
            mlflow.log_metrics({f"val_{target}_{k}": v for k, v in m.items()})
            mlflow.log_metrics({f"val_{target}_baseline_{k}": v for k, v in b.items()})
            if target == "spam":
                nb = naive_bayes_pipeline().fit(tr["text"], tr[col])
                mlflow.log_metrics(
                    {f"val_spam_naive_bayes_{k}": v for k, v in scores(va[col], nb.predict(va["text"])).items()}
                )

            labels = sorted(tr[col].unique())
            mlflow.log_text(
                classification_report(va[col], pred, zero_division=0), f"reports/{target}_classification_report.txt"
            )
            mlflow.log_dict(
                {"labels": labels, "matrix": confusion_matrix(va[col], pred, labels=labels).tolist()},
                f"reports/{target}_confusion_matrix.json",
            )

            info = mlflow.sklearn.log_model(model, name=target)
            joblib.dump(model, out_dir / f"{target}.joblib")
            meta["models"][target] = {"model_uri": info.model_uri, "val": m, "val_baseline": b}
            print(f"{target:10s} val {m}  baseline {b}")

        meta["run_id"] = run.info.run_id
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
