"""ml-inference-service: serves the promoted models (M1 spam, M2 importance, M3 category).

- Loads the frozen bundle copied into the image (models/bundle.joblib). If no
  model was promoted yet, it falls back on the rule-based baselines.
- POST /predict is protected by an API key (header X-API-Key).
- Every prediction is logged: model version, timestamp, input hash, output.
- /metrics exposes predictions per class and per model version, and the drift
  flag written by monitoring/drift.py (Grafana alert).
"""

import hashlib
import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import joblib
from common.baselines import category_baseline, importance_baseline, is_newsletter, spam_baseline
from common.config import Settings, get_settings
from common.db import make_base
from common.enums import CATEGORIES
from common.schemas import CamelModel
from common.service import create_service_app, get_db
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from prometheus_client import Counter, Gauge, Histogram
from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, Session, mapped_column

log = logging.getLogger(__name__)
SCHEMA = "ml"
Base = make_base(SCHEMA)

PREDICTIONS = Counter(
    "social_inbox_predictions_total", "Predictions by model, label and version", ["model", "label", "version"]
)
CONFIDENCE = Histogram(
    "social_inbox_prediction_confidence",
    "Model confidence",
    ["model"],
    buckets=[0.3, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0],
)
DRIFT = Gauge("social_inbox_drift_detected", "1 if the last Evidently report detected drift")
DRIFT_SHARE = Gauge("social_inbox_drift_share", "Share of drifted features in the last report")
CRITICAL_RECALL = Gauge(
    "social_inbox_critical_recall", "Lowest measured critical recall across reviewed model versions"
)


class PredictionLog(Base):
    __tablename__ = "prediction_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
    model_version: Mapped[str] = mapped_column(String(100))
    input_hash: Mapped[str] = mapped_column(String(64), index=True)  # no raw text: privacy
    message_id: Mapped[str] = mapped_column(String(32), default="")
    output: Mapped[dict] = mapped_column(JSON)


# ----------------------------------------------------------------------------- model bundle
class Bundle:
    """The 3 promoted pipelines, or the baselines when none was promoted."""

    def __init__(self, path: str):
        p = Path(path)
        if p.exists():
            data = joblib.load(p)
            self.version, self.models = data["version"], data["models"]
        else:
            log.warning("no bundle at %s: using rule-based baselines", path)
            self.version, self.models = "baseline:0", None

    def _predict(self, key: str, text: str, fallback) -> tuple[str, float, dict]:
        if self.models is None:
            return fallback(text), 0.7, {}
        model = self.models[key]
        proba = model.predict_proba([text])[0]
        probs = dict(zip(model.classes_, proba.tolist(), strict=True))
        label = max(probs, key=probs.get)
        return label, probs[label], probs

    def predict(self, text: str) -> dict:
        spam_label, _spam_conf, spam_probs = self._predict("spam", text, spam_baseline)
        p_ham = spam_probs.get("ham", 1.0 if spam_label == "ham" else 0.0)
        p_phish = spam_probs.get("phishing", 1.0 if spam_label == "phishing" else 0.0)
        score = round((1 - p_ham) * 100)

        # Verdict: the model gives probabilities, the thresholds decide.
        if spam_label == "phishing" or p_phish >= 0.5:
            verdict = "phishing"
        elif spam_label == "spam" and p_ham < 0.5:
            verdict = "spam"
        elif 0.3 <= 1 - p_ham:
            verdict = "suspect"  # human review in the Spam screen
        elif is_newsletter(text):
            verdict = "newsletter"
        else:
            verdict = "clean"

        level, level_conf, _ = self._predict("importance", text, importance_baseline)
        cat, cat_conf, _ = self._predict("category", text, category_baseline)
        return {
            "spam": {"verdict": verdict, "score": score},
            "importance": {"level": level, "confidence": round(level_conf, 3)},
            "category": {"id": cat, "label": CATEGORIES[cat], "confidence": round(cat_conf, 3)},
            "modelVersion": self.version,
        }


# ----------------------------------------------------------------------------- routes
class PredictRequest(CamelModel):
    text: str
    channel: str = ""
    message_id: str = ""


router = APIRouter()


def check_api_key(request: Request, x_api_key: str | None = Header(None)) -> None:
    if x_api_key != request.app.state.settings.ml_api_key:
        raise HTTPException(401, "not_authenticated")


@router.post("/predict", dependencies=[Depends(check_api_key)])
def predict(body: PredictRequest, request: Request, db: Session = Depends(get_db)) -> dict:
    bundle: Bundle = request.app.state.bundle
    out = bundle.predict(body.text)
    db.add(
        PredictionLog(
            model_version=out["modelVersion"],
            input_hash=hashlib.sha256(body.text.encode()).hexdigest(),
            message_id=body.message_id,
            output=out,
        )
    )
    db.commit()
    v = out["modelVersion"]
    PREDICTIONS.labels("spam", out["spam"]["verdict"], v).inc()
    PREDICTIONS.labels("importance", out["importance"]["level"], v).inc()
    PREDICTIONS.labels("category", out["category"]["id"], v).inc()
    CONFIDENCE.labels("importance").observe(out["importance"]["confidence"])
    CONFIDENCE.labels("category").observe(out["category"]["confidence"])
    return out


@router.get("/model", dependencies=[Depends(check_api_key)])
def model_info(request: Request) -> dict:
    return {"version": request.app.state.bundle.version}


@router.get("/predictions", dependencies=[Depends(check_api_key)])
def recent_predictions(limit: int = 20, db: Session = Depends(get_db)) -> list[dict]:
    """Prediction log (scenario 5: shows which model version was used)."""
    rows = db.query(PredictionLog).order_by(PredictionLog.id.desc()).limit(limit)
    return [
        {
            "createdAt": r.created_at.isoformat(),
            "modelVersion": r.model_version,
            "inputHash": r.input_hash,
            "messageId": r.message_id,
            "output": r.output,
        }
        for r in rows
    ]


def refresh_drift_gauge(path: str) -> None:
    """Expose the result of the last Evidently report (written by monitoring/drift.py)."""
    try:
        status = json.loads(Path(path).read_text())
        DRIFT.set(1 if status.get("drift_detected") else 0)
        DRIFT_SHARE.set(status.get("drift_share", 0))
    except (FileNotFoundError, ValueError):
        DRIFT.set(0)
        DRIFT_SHARE.set(0)
    try:
        quality = json.loads(Path(path).with_name("quality_status.json").read_text())
        recall = quality.get("critical_recall")
        CRITICAL_RECALL.set(-1 if recall is None else recall)
    except (FileNotFoundError, ValueError):
        CRITICAL_RECALL.set(-1)


def create_app(settings: Settings | None = None):
    settings = settings or get_settings()

    def startup(app):
        app.state.bundle = Bundle(settings.model_bundle_path)
        log.info("serving model bundle %s", app.state.bundle.version)

    app = create_service_app("ml-inference-service", settings, Base, SCHEMA, [router], startup)

    @app.middleware("http")
    async def drift_on_scrape(request: Request, call_next):
        if request.url.path == "/metrics":  # re-read the drift status at each Prometheus scrape
            refresh_drift_gauge(settings.drift_status_path)
        return await call_next(request)

    return app


app = create_app()
