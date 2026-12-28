"""Serve the weekly monitoring deployment and an on-demand DVC candidate run."""

import json
import os
import subprocess
import sys
from pathlib import Path

from prefect import flow, serve, task

from monitoring.drift import run_weekly

ROOT = Path(__file__).resolve().parents[1]


@task(retries=2, retry_delay_seconds=30)
def collect_weekly_report() -> dict:
    from common.config import get_settings

    settings = get_settings()
    return run_weekly(
        os.getenv("MONITORING_API_URL", "http://localhost:8000"),
        settings.seed_admin_email,
        settings.seed_admin_password,
    )


@flow(name="social-inbox-monitoring", log_prints=True)
def weekly_monitoring() -> dict:
    report = collect_weekly_report()
    print(json.dumps(report))
    return report


@flow(name="social-inbox-training", log_prints=True)
def train_candidate() -> dict:
    subprocess.run([sys.executable, "-m", "dvc", "repro"], cwd=ROOT, check=True)
    report = json.loads((ROOT / "metrics" / "metrics.json").read_text(encoding="utf-8"))
    print(json.dumps(report))
    return report


if __name__ == "__main__":
    serve(
        weekly_monitoring.to_deployment(name="weekly", cron="0 8 * * 1", concurrency_limit=1),
        train_candidate.to_deployment(name="train-candidate", concurrency_limit=1),
    )
