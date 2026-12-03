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
    """Re-enqueue active runs that lost their driver or their queue message, keeping
    their fair queue order (data-model.md 7.1, orchestrator/queue_order.py)."""
    from orchestrator.config import config_from_env
    from orchestrator.queue_order import recover

    config = config_from_env()

    def send(run_id, priority, task_id):
        options = {"args": [str(run_id)]}
        if priority is not None:
            options["priority"] = priority
        if task_id is not None:
            options["task_id"] = task_id
        run_pipeline.apply_async(**options)

    db = SessionLocal()
    try:
        sent = recover(
            db,
            send,
            lease_seconds=config.lease_seconds,
            queued_recovery_seconds=config.queued_recovery_seconds,
        )
    finally:
        db.close()
    return len(sent)
