"""Fair order of pipeline runs on the ``pipelines`` queue (card UPLOAD-01).

Shared by the API (``app.api.v1.runs``, when a run is created or resumed) and the
worker (``worker.tasks.recover_pipeline_runs``), so that a run keeps its place whoever
enqueues it.

- **Priority.** A run is sent with priority = the number of queued or running runs of
  the same creator that were created before it, capped at ``PRIORITY_LEVELS - 1``.
  With the Redis transport (``worker.celery_app``: one list per level) 0 is served
  first and each level is first in, first out. A user's first waiting run therefore
  goes before anybody's second, so a batch of one user does not hold back the others.
- **Recovery** (docs/data-model.md 7.1). A ``running`` run whose heartbeat is older than
  the lease lost its driver: it is re-enqueued at once, at level 0, as before. A
  ``queued`` run was never claimed: its message normally just waits in Redis behind
  other runs, which can take hours on a small server. It is re-enqueued only when it
  has waited longer than ``queued_recovery_seconds`` (lost message: broker failure at
  enqueue, Redis restarted without persistence), at its fair priority, in creation
  order. Before sending, the run's lease owner is moved to the new task id with a
  compare-and-set that also refreshes ``updated_at``, so the same run is not
  re-enqueued again for another ``queued_recovery_seconds`` and the recovery never
  piles up copies. If the old message still exists, whichever copy a worker takes
  first drives the run and the other finds it claimed or final: both copies sit at a
  fair level, so recovery never moves a run ahead of other users' runs.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from app.models._common import utcnow
from app.models.pipeline_run import LEGACY_PIPELINE_ID, PipelineRun

# Priority levels of the ``pipelines`` queue; ``worker.celery_app`` creates one Redis
# list per level.
PRIORITY_LEVELS = 10

# Statuses that hold a place in the queue or on a worker.
WAITING_OR_RUNNING = ("queued", "running")

# Default of ``ORCHESTRATOR_QUEUED_RECOVERY_SECONDS``.
DEFAULT_QUEUED_RECOVERY_SECONDS = 3600


def fair_priority(db: Session, run: PipelineRun) -> int:
    """Queue level of ``run``: queued or running runs of its creator created before it."""
    earlier = db.scalar(
        select(func.count())
        .select_from(PipelineRun)
        .where(
            PipelineRun.created_by_user_id == run.created_by_user_id,
            PipelineRun.status.in_(WAITING_OR_RUNNING),
            PipelineRun.id != run.id,
            or_(
                PipelineRun.created_at < run.created_at,
                and_(
                    PipelineRun.created_at == run.created_at,
                    PipelineRun.id < run.id,
                ),
            ),
        )
    )
    return min(int(earlier or 0), PRIORITY_LEVELS - 1)


# send(run_id, priority, task_id): enqueue ``run_pipeline``; priority None = level 0
# and task_id None = let Celery choose.
Sender = Callable[[uuid.UUID, int | None, str | None], object]


def recover(
    db: Session,
    send: Sender,
    *,
    lease_seconds: int,
    queued_recovery_seconds: int,
    now: datetime | None = None,
) -> list[uuid.UUID]:
    """Re-enqueue the active runs that lost their driver or their queue message (see
    the module docstring). Returns the re-enqueued run ids, oldest first."""
    now = now or utcnow()
    lost_driver = now - timedelta(seconds=lease_seconds)
    lost_message = now - timedelta(seconds=queued_recovery_seconds)
    rows = db.execute(
        select(PipelineRun.id, PipelineRun.status)
        .where(
            PipelineRun.pipeline_id != LEGACY_PIPELINE_ID,
            or_(
                and_(
                    PipelineRun.status == "running",
                    PipelineRun.updated_at < lost_driver,
                ),
                and_(
                    PipelineRun.status == "queued",
                    PipelineRun.updated_at < lost_message,
                ),
            ),
        )
        .order_by(PipelineRun.created_at, PipelineRun.id)
    ).all()
    sent: list[uuid.UUID] = []
    for run_id, status in rows:
        if status == "running":
            send(run_id, None, None)
            sent.append(run_id)
            continue
        task_id = str(uuid.uuid4())
        moved = db.execute(
            update(PipelineRun)
            .where(
                PipelineRun.id == run_id,
                PipelineRun.status == "queued",
                PipelineRun.updated_at < lost_message,
            )
            .values(orchestrator_task_id=task_id, updated_at=now)
            .execution_options(synchronize_session=False)
        )
        db.commit()
        if moved.rowcount != 1:  # claimed or changed meanwhile
            continue
        run = db.get(PipelineRun, run_id)
        db.refresh(run)
        send(run_id, fair_priority(db, run), task_id)
        sent.append(run_id)
    return sent
