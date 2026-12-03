import os

from celery import Celery

from app.core.config import get_settings
from orchestrator.queue_order import PRIORITY_LEVELS

settings = get_settings()

# Celery reads CELERY_BROKER_URL / CELERY_RESULT_BACKEND from the environment before its
# constructor arguments and its configuration, so the URLs there must be the final ones:
# the settings add REDIS_PASSWORD to them (idempotent: a URL with credentials is kept).
for _name, _url in (
    ("CELERY_BROKER_URL", settings.celery_broker_url),
    ("CELERY_RESULT_BACKEND", settings.celery_result_backend),
):
    if _name in os.environ:
        os.environ[_name] = _url

celery_app = Celery(
    "neuroimagen_worker",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["worker.tasks"],
)

# Pipeline drivers run for hours on their own queue. Only task_routes is set (no
# task_queues): a worker started without ``-Q`` consumes just the default queue, and
# only the pipeline-worker service (``-Q pipelines``) consumes this one.
PIPELINE_QUEUE = "pipelines"
# Fair order of pipeline runs (card UPLOAD-01, orchestrator/queue_order.py): runs are
# sent with a priority 0..9. With the Redis transport a message goes to one list per
# priority level and workers pop the lists in this order, so 0 is served first; within
# a level the order stays first in, first out. One step per level, so that every level
# is distinct (the default groups them in fours). The api and the pipeline-worker must
# run the same setting: a worker without it never reads levels 1, 2, 4, 5, 7 and 8.
PIPELINE_PRIORITY_LEVELS = PRIORITY_LEVELS

celery_app.conf.update(
    # Set explicitly as well (see the environment note above).
    broker_url=settings.celery_broker_url,
    result_backend=settings.celery_result_backend,
    task_routes={
        "worker.tasks.run_pipeline": {"queue": PIPELINE_QUEUE},
        "worker.tasks.recover_pipeline_runs": {"queue": PIPELINE_QUEUE},
    },
    task_track_started=True,
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={"priority_steps": list(range(PIPELINE_PRIORITY_LEVELS))},
    # Crash recovery of pipeline runs (docs/data-model.md 7.1). Only effective
    # when a beat process runs (celery -A worker.celery_app.celery_app beat).
    beat_schedule={
        "recover-pipeline-runs": {
            "task": "worker.tasks.recover_pipeline_runs",
            "schedule": 300.0,
        },
    },
)
