# MLflow tracking server + model registry, same MLflow version as the training code.
# Artifacts are stored on a Docker volume (no MinIO needed: the official
# minio/minio image is no longer published on Docker Hub).
FROM python:3.12-slim
WORKDIR /srv
RUN pip install --no-cache-dir "poetry>=2,<3" poetry-plugin-export
COPY pyproject.toml poetry.lock ./
RUN poetry export --only ml --without-hashes -f requirements.txt -o req.txt \
 && grep -iE "^(mlflow|mlflow-skinny|mlflow-tracing)==" req.txt > mlflow.txt \
 && pip install --no-cache-dir -r mlflow.txt
RUN mkdir -p /mlflow
EXPOSE 5000
