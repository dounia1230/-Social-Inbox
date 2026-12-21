"""dashboard-service: aggregates the statistics of the dashboard (F-13).

It reads raw rows from the workflow-service API (never its tables) and
computes the JSON of GET /stats (Contrat d'API, section 08).
"""

from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx
from common.config import Settings, get_settings
from common.db import make_base
from common.enums import CATEGORIES
from common.service import create_service_app, require_internal_key
from fastapi import APIRouter, Depends, Request

SCHEMA = "dashboard"
Base = make_base(SCHEMA)  # no table yet: stats are computed on the fly
TARGET_MINUTES = {"critical": 15, "high": 60, "medium": 240, "low": 1440}

router = APIRouter(prefix="/internal", dependencies=[Depends(require_internal_key)])


def parse(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


def minutes(m: dict) -> float | None:
    sent, received = parse(m["sentAt"]), parse(m["receivedAt"])
    return (sent - received).total_seconds() / 60 if sent and received else None


def compute_stats(raw: dict, days: int, now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    start, prev_start = now - timedelta(days=days), now - timedelta(days=2 * days)
    msgs = [m for m in raw["messages"] if parse(m["receivedAt"]) >= start]
    prev = [m for m in raw["messages"] if prev_start <= parse(m["receivedAt"]) < start]
    ids = {m["id"] for m in msgs}
    real = [m for m in msgs if m["status"] != "spam"]

    def avg_first_response(rows):
        values = [minutes(m) for m in rows if minutes(m) is not None]
        return round(sum(values) / len(values)) if values else None  # None: nothing answered yet

    decided = [
        d
        for d in raw["drafts"]
        if d["messageId"] in ids and d["generator"] != "manual" and d["status"] in ("sent", "rejected", "failed")
    ]
    n_dec = len(decided) or 1
    rejected = sum(d["status"] == "rejected" for d in decided)
    modified = sum(d["status"] != "rejected" and d["edited"] for d in decided)

    def in_target(rows):
        done = [m for m in rows if minutes(m) is not None]
        if not done:
            return None
        ok = sum(minutes(m) <= TARGET_MINUTES[m["riskLevel"]] for m in done)
        return round(100 * ok / len(done))

    by_channel = Counter(m["channel"] for m in real)
    total_real = len(real) or 1
    by_day = Counter(parse(m["receivedAt"]).date().isoformat() for m in msgs)
    by_risk = Counter(m["riskLevel"] for m in real)

    corrections = Counter(
        lb["messageId"]
        for lb in raw["labels"]
        if lb["field"] in ("category", "spam_label", "importance") and lb["messageId"] in ids
    )
    cat_rows = []
    for cid, label in CATEGORIES.items():
        in_cat = [m for m in real if m["category"] == cid]
        corrected = sum(corrections[m["id"]] > 0 for m in in_cat)
        precision = round(100 * (1 - corrected / len(in_cat))) if in_cat else 100
        cat_rows.append(
            {
                "category": label,
                "precision": precision,
                "corrections": corrected,
                "advice": "Description trop large" if in_cat and precision < 90 else None,
            }
        )

    today = now.date().isoformat()
    return {
        "firstResponseMinutes": {
            "current": avg_first_response(real),
            "previous": avg_first_response([m for m in prev if m["status"] != "spam"]),
        },
        "drafts": {
            "acceptedRate": round(100 * (n_dec - rejected - modified) / n_dec) if decided else 0,
            "modifiedRate": round(100 * modified / n_dec) if decided else 0,
            "rejectedRate": round(100 * rejected / n_dec) if decided else 0,
        },
        "processed": {
            "total": len(msgs),
            "spamToday": sum(m["status"] == "spam" and m["receivedAt"].startswith(today) for m in msgs),
        },
        "slaRespected": {
            "overall": in_target(real),
            "critical": in_target([m for m in real if m["riskLevel"] == "critical"]),
        },
        "byChannel": [{"channel": c, "rate": round(100 * n / total_real)} for c, n in by_channel.most_common()],
        "byDay": [
            {
                "date": (start + timedelta(days=i + 1)).date().isoformat(),
                "count": by_day.get((start + timedelta(days=i + 1)).date().isoformat(), 0),
            }
            for i in range(days)
        ],
        "byRisk": {lv: round(100 * by_risk.get(lv, 0) / total_real) for lv in ("low", "medium", "high", "critical")},
        "classificationQuality": cat_rows,
        "responseTimeByRisk": [
            {
                "level": lv,
                "avgMinutes": avg_first_response([m for m in real if m["riskLevel"] == lv]),
                "inTargetRate": in_target([m for m in real if m["riskLevel"] == lv]),
            }
            for lv in ("critical", "high", "medium", "low")
        ],
        "suggestion": None,
    }


@router.get("/stats")
def stats(request: Request, days: int = 7) -> dict:
    r = request.app.state.workflow.get("/internal/stats-data", params={"days": days})
    r.raise_for_status()
    return compute_stats(r.json(), days)


def create_app(settings: Settings | None = None, workflow: httpx.Client | None = None):
    settings = settings or get_settings()
    app = create_service_app("dashboard-service", settings, Base, SCHEMA, [router])
    app.state.workflow = workflow or httpx.Client(
        base_url=settings.workflow_url, headers={"X-Internal-Key": settings.internal_api_key}, timeout=15
    )
    return app


app = create_app()
