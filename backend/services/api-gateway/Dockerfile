# api-gateway – build from the repository root:
#   docker build -f backend/services/api-gateway/Dockerfile .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    POETRY_VIRTUALENVS_CREATE=false \
    POETRY_NO_INTERACTION=1

WORKDIR /srv

# 1. Dependencies first (cached layer as long as pyproject/lock don't change).
#    Same locked scikit-learn version as in training (poetry.lock).
RUN pip install --no-cache-dir "poetry>=2,<3"
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root

# 2. Shared library + service code
COPY backend/libs/common /srv/libs/common
COPY backend/services/api-gateway /srv/service
ENV PYTHONPATH=/srv/libs/common:/srv/service
WORKDIR /srv/service

RUN useradd --create-home app && chown -R app /srv/service
USER app

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
# --proxy-headers: behind nginx, keep the real client IP (login rate limit)
CMD ["uvicorn", "gateway.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
