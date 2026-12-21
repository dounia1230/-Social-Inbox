"""Promote the candidate models to production: an explicit, human decision.

    python -m ml.promote                 # asks for confirmation
    python -m ml.promote --yes           # no question (CI, scripts)
    python -m ml.promote --rollback      # champion <- previous version, in < 5 min

What it does:
1. refuses if metrics/metrics.json says a threshold or a baseline was missed;
2. registers the 3 models in the MLflow Model Registry and moves the alias
   `champion` onto the new versions (a run is never champion automatically);
3. exports the frozen bundle (3 pipelines + versions) to
   backend/services/ml-inference-service/models/bundle.joblib, which is copied
   into the Docker image. Rebuild the image to serve it:
       docker compose up -d --build ml-inference-service
"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import joblib
import mlflow
import mlflow.sklearn
from mlflow import MlflowClient

NAMES = {"spam": "social-inbox-spam", "importance": "social-inbox-importance", "category": "social-inbox-category"}
BUNDLE = Path("backend/services/ml-inference-service/models/bundle.joblib")
ALIAS = "champion"


def export_bundle(client: MlflowClient, out: Path = BUNDLE) -> str:
    models, versions = {}, {}
    for key, name in NAMES.items():
        mv = client.get_model_version_by_alias(name, ALIAS)
        models[key] = mlflow.sklearn.load_model(f"models:/{name}@{ALIAS}")
        versions[key] = int(mv.version)
    version = "risk:{importance}|spam:{spam}|category:{category}".format(**versions)
    out.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {"version": version, "versions": versions, "models": models, "exported_at": datetime.now(UTC).isoformat()}, out
    )
    (out.parent / "bundle.json").write_text(json.dumps({"version": version, "versions": versions}, indent=2))
    return version


def promote(client: MlflowClient, candidate_dir: Path) -> None:
    meta = json.loads((candidate_dir / "meta.json").read_text())
    for key, name in NAMES.items():
        mv = mlflow.register_model(meta["models"][key]["model_uri"], name)
        client.set_registered_model_alias(name, ALIAS, mv.version)
        client.set_model_version_tag(name, mv.version, "promoted_at", datetime.now(UTC).isoformat())
        print(f"{name}: version {mv.version} is now @{ALIAS}")


def rollback(client: MlflowClient) -> None:
    for name in NAMES.values():
        current = int(client.get_model_version_by_alias(name, ALIAS).version)
        if current <= 1:
            sys.exit(f"{name}: no previous version to roll back to")
        client.set_registered_model_alias(name, ALIAS, str(current - 1))
        print(f"{name}: @{ALIAS} moved back from v{current} to v{current - 1}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--metrics", default="metrics/metrics.json")
    parser.add_argument("--candidate", default="models/candidate")
    parser.add_argument("--yes", action="store_true", help="skip the confirmation question")
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()

    mlflow.set_tracking_uri(os.environ.get("MLFLOW_TRACKING_URI", "sqlite:///mlflow.db"))
    client = MlflowClient()

    if args.rollback:
        rollback(client)
    else:
        report = json.loads(Path(args.metrics).read_text())
        if not report["all_passed"]:
            print(json.dumps({"passed": report["passed"], "beats_baseline": report["beats_baseline"]}, indent=2))
            sys.exit("REFUSED: thresholds or baselines not met, nothing promoted.")
        print(json.dumps(report["values"], indent=2))
        if not args.yes and input("Promote these models to champion? [y/N] ").strip().lower() != "y":
            sys.exit("Cancelled.")
        promote(client, Path(args.candidate))

    version = export_bundle(client)
    print(f"Bundle exported: {version} -> {BUNDLE}")
    print("Serve it with: docker compose up -d --build ml-inference-service")


if __name__ == "__main__":
    main()
