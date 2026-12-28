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
from tempfile import TemporaryDirectory

import joblib
import mlflow
import mlflow.sklearn
from mlflow import MlflowClient

NAMES = {"spam": "social-inbox-spam", "importance": "social-inbox-importance", "category": "social-inbox-category"}
BUNDLE = Path("backend/services/ml-inference-service/models/bundle.joblib")
ALIAS = "champion"
PREVIOUS = "previous_champion"


def export_bundle(versions: dict[str, int], out: Path) -> str:
    models = {key: mlflow.sklearn.load_model(f"models:/{name}/{versions[key]}") for key, name in NAMES.items()}
    version = "risk:{importance}|spam:{spam}|category:{category}".format(**versions)
    joblib.dump(
        {"version": version, "versions": versions, "models": models, "exported_at": datetime.now(UTC).isoformat()}, out
    )
    out.with_suffix(".json").write_text(json.dumps({"version": version, "versions": versions}, indent=2))
    return version


def apply_release(client: MlflowClient, previous: dict[str, int], versions: dict[str, int], out: Path) -> str:
    """Validate all artifacts before changing any alias. Restore aliases if an update fails."""
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as directory:
        staged = Path(directory) / out.name
        metadata = out.with_suffix(".json")
        original_metadata = metadata.read_bytes() if metadata.exists() else None
        version = export_bundle(versions, staged)
        changed = []
        metadata_changed = False
        try:
            for key, name in NAMES.items():
                changed.append(key)
                client.set_registered_model_alias(name, ALIAS, str(versions[key]))
            staged.with_suffix(".json").replace(metadata)
            metadata_changed = True
            staged.replace(out)
        except Exception as error:
            if metadata_changed:
                try:
                    if original_metadata is None:
                        metadata.unlink(missing_ok=True)
                    else:
                        metadata.write_bytes(original_metadata)
                except OSError as restore_error:
                    error.add_note(f"Could not restore bundle metadata: {restore_error}")
            for key in reversed(changed):
                name = NAMES[key]
                try:
                    if previous[key]:
                        client.set_registered_model_alias(name, ALIAS, str(previous[key]))
                    else:
                        client.delete_registered_model_alias(name, ALIAS)
                except Exception as restore_error:
                    error.add_note(f"Could not restore {name}@{ALIAS}: {restore_error}")
            raise
    return version


def promote(client: MlflowClient, candidate_dir: Path, out: Path = BUNDLE) -> str:
    meta = json.loads((candidate_dir / "meta.json").read_text())
    versions = {
        key: int(mlflow.register_model(meta["models"][key]["model_uri"], name).version) for key, name in NAMES.items()
    }
    previous = {key: int(client.get_registered_model(name).aliases.get(ALIAS, "0")) for key, name in NAMES.items()}
    for key, name in NAMES.items():
        client.set_model_version_tag(name, str(versions[key]), PREVIOUS, str(previous[key]))
    version = apply_release(client, previous, versions, out)
    promoted_at = datetime.now(UTC).isoformat()
    for key, name in NAMES.items():
        client.set_model_version_tag(name, str(versions[key]), "promoted_at", promoted_at)
    return version


def rollback(client: MlflowClient, out: Path = BUNDLE) -> str:
    previous, versions = {}, {}
    for key, name in NAMES.items():
        current = client.get_model_version_by_alias(name, ALIAS)
        previous[key] = int(current.version)
        if PREVIOUS in current.tags:
            target = int(current.tags[PREVIOUS])
        else:
            # Legacy releases recorded promotion time but did not record their predecessor.
            promoted_at = current.tags.get("promoted_at", "")
            historical = [
                item
                for item in client.search_model_versions(f"name = '{name}'")
                if "promoted_at" in item.tags and item.tags["promoted_at"] < promoted_at
            ]
            latest = max(historical, default=None, key=lambda item: item.tags["promoted_at"])
            target = int(latest.version) if latest else 0
        if target <= 0 or target == previous[key]:
            sys.exit(f"{name}: no previous champion recorded")
        versions[key] = target
    return apply_release(client, previous, versions, out)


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
        version = rollback(client)
    else:
        report = json.loads(Path(args.metrics).read_text())
        if not report["all_passed"]:
            print(json.dumps({"passed": report["passed"], "beats_baseline": report["beats_baseline"]}, indent=2))
            sys.exit("REFUSED: thresholds or baselines not met, nothing promoted.")
        print(json.dumps(report["values"], indent=2))
        if not args.yes and input("Promote these models to champion? [y/N] ").strip().lower() != "y":
            sys.exit("Cancelled.")
        version = promote(client, Path(args.candidate))

    print(f"Bundle exported: {version} -> {BUNDLE}")
    print("Serve it with: docker compose up -d --build ml-inference-service")


if __name__ == "__main__":
    main()
