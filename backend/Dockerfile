FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
# Synthetic example lesion masks (CC0) for the opt-in EXAMPLE_INPUTS_DIR feature; the manifest is
# in backend/example_inputs. Nothing is offered unless EXAMPLE_INPUTS_DIR is set.
COPY fixtures/data/mni_masks/lesion_left_medium.nii.gz fixtures/data/mni_masks/lesion_right_medium.nii.gz /app/backend/example_inputs/
COPY worker /app/worker
COPY orchestrator /app/orchestrator
COPY contracts /app/contracts
# Platform citation metadata: the orchestrator copies it into run records (contract 1.3).
COPY CITATION.cff /app/CITATION.cff

ENV PYTHONPATH=/app:/app/backend
WORKDIR /app/backend

# Proxy headers are trusted only from FORWARDED_ALLOW_IPS (uvicorn default 127.0.0.1);
# docker-compose.yml overrides this command and trusts the Compose network.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
