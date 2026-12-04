# Slim orchestrator worker (card F0-15): platform code only, no processor inside.
#
# Pipeline steps run as their own containers through the docker executor (socket
# proxy, docs/deployment.md) or on the HPC; this image only orchestrates. Used by the
# `worker`, `pipeline-worker` and `beat` services of docker-compose.yml.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY worker /app/worker
COPY orchestrator /app/orchestrator
COPY contracts /app/contracts
# Platform citation metadata: the orchestrator copies it into run records (contract 1.3).
COPY CITATION.cff /app/CITATION.cff

ENV PYTHONPATH=/app:/app/backend
WORKDIR /app/backend

CMD ["celery", "-A", "worker.celery_app.celery_app", "worker", "--loglevel=INFO", "--concurrency=1"]
