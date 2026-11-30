"""Celery tasks of the pipeline orchestrator.

``run_pipeline`` drives one pipeline run to a final state; ``recover_pipeline_runs``
re-enqueues active runs whose driver stopped heartbeating (docs/data-model.md 7.1).
Both are routed to the ``pipelines`` queue (worker/celery_app.py).
"""

import socket
from uuid import UUID

from celery.utils.log import get_task_logger

from app.core.config import get_settings
from app.db.session import SessionLocal
from worker.celery_app import celery_app

logger = get_task_logger(__name__)


def _orchestrator():
    from orchestrator.config import build_orchestrator

    settings = get_settings()
    return build_orchestrator(SessionLocal, settings.storage_root, settings=settings)


@celery_app.task(name="worker.tasks.run_pipeline", bind=True, max_retries=0)
def run_pipeline(self, run_id: str) -> str:
    """Drive one pipeline run to a final state (orchestrator.engine).

    Cancellation is requested through ``pipeline_runs.cancel_requested_at``, not
    by revoking this task: the orchestrator propagates it to the executor and
    records the outcome. ``self.request.id`` is the lease owner.
    """
    owner = self.request.id or f"local-{socket.gethostname()}"
    result = _orchestrator().drive(UUID(run_id), owner)
    logger.info("Pipeline run %s: %s", run_id, result.value)
    return result.value


@celery_app.task(name="worker.tasks.recover_pipeline_runs")
def recover_pipeline_runs() -> int:
    """Re-enqueue active runs whose driver stopped heartbeating (data-model.md 7.1)."""
    from orchestrator.config import config_from_env
    from orchestrator.engine import stale_runs

    db = SessionLocal()
    try:
        run_ids = stale_runs(db, config_from_env().lease_seconds)
    finally:
        db.close()
    for run_id in run_ids:
        run_pipeline.delay(str(run_id))
    return len(run_ids)
