from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

import redis
from fastapi import (
    APIRouter,
    Depends,
)
from sqlalchemy import and_, func, select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.case import Case
from app.models.pipeline_run import PipelineRun, RunSlot, StepRun
from app.models.user import User, UserRole
from app.schemas.admin import (
    AdminDashboardRead,
    AdminFailedStepRead,
    AdminQueueSummary,
    AdminServiceHealth,
    AdminStorageSummary,
    AdminUserSummary,
)
from app.services.auth import (
    require_admin,
)
from app.services.quota import storage_used
from app.services.retention import NO_RUN_STATUS

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/admin/dashboard", response_model=AdminDashboardRead)
def admin_dashboard(
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AdminDashboardRead:
    """Operational summary over the case/run model: cases by the status of their latest
    run, step attempts by status, storage, users and service health."""
    cases_by_status = _cases_by_status(db)
    step_runs_by_status = _step_runs_by_status(db)
    worker_stats, worker_error = _inspect_worker_stats()
    worker_capacity = _worker_capacity(settings, worker_stats)
    queue = AdminQueueSummary(
        queued=step_runs_by_status.get("queued", 0),
        processing=step_runs_by_status.get("running", 0),
        failed=step_runs_by_status.get("failed", 0),
        worker_replicas=worker_capacity["worker_replicas"],
        worker_concurrency=worker_capacity["worker_concurrency"],
        processing_capacity=worker_capacity["processing_capacity"],
    )
    queue.active = queue.queued + queue.processing
    queue.processing_available = max(0, queue.processing_capacity - queue.processing)
    users = _user_summary(db)
    storage = _storage_summary(settings.storage_root, storage_used(db, None))
    services = _service_health(db, settings, worker_stats, worker_error)
    recent_failed_steps = [
        AdminFailedStepRead(
            step_run_id=step.id,
            pipeline_run_id=step.pipeline_run_id,
            case_id=case_id,
            slot=slot,
            attempt=step.attempt,
            failure_code=step.failure_code,
            failure_message=step.failure_message,
            queued_at=step.queued_at,
            finished_at=step.finished_at,
        )
        for step, case_id, slot in db.execute(
            select(StepRun, PipelineRun.case_id, RunSlot.slot)
            .join(PipelineRun, PipelineRun.id == StepRun.pipeline_run_id)
            .join(RunSlot, RunSlot.id == StepRun.run_slot_id)
            .where(StepRun.status == "failed")
            .order_by(StepRun.queued_at.desc())
            .limit(5)
        ).all()
    ]
    alerts = _dashboard_alerts(queue, storage, services)
    return AdminDashboardRead(
        generated_at=datetime.utcnow(),
        queue=queue,
        users=users,
        cases_by_status=cases_by_status,
        step_runs_by_status=step_runs_by_status,
        storage=storage,
        services=services,
        recent_failed_steps=recent_failed_steps,
        alerts=alerts,
    )


def _cases_by_status(db: Session) -> dict[str, int]:
    """Non-deleted cases by the status of their latest run (``no_run`` without runs)."""
    ranked = select(
        PipelineRun.case_id,
        PipelineRun.status,
        func.row_number()
        .over(
            partition_by=PipelineRun.case_id,
            order_by=(PipelineRun.created_at.desc(), PipelineRun.id.desc()),
        )
        .label("rn"),
    ).subquery()
    rows = db.execute(
        select(ranked.c.status, func.count())
        .select_from(Case)
        .outerjoin(ranked, and_(ranked.c.case_id == Case.id, ranked.c.rn == 1))
        .where(Case.deleted_at.is_(None))
        .group_by(ranked.c.status)
    ).all()
    return {(status or NO_RUN_STATUS): count for status, count in rows}


def _step_runs_by_status(db: Session) -> dict[str, int]:
    return {
        status: count
        for status, count in db.execute(
            select(StepRun.status, func.count()).group_by(StepRun.status)
        ).all()
    }


def _user_summary(db: Session) -> AdminUserSummary:
    visible_users = User.deleted_at.is_(None)
    total = db.scalar(select(func.count()).select_from(User).where(visible_users)) or 0
    active = (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(visible_users, User.is_active.is_(True))
        )
        or 0
    )
    admins = (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(visible_users, User.role == UserRole.admin.value)
        )
        or 0
    )
    researchers = (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(visible_users, User.role == UserRole.researcher.value)
        )
        or 0
    )
    return AdminUserSummary(
        total=total, active=active, admins=admins, researchers=researchers
    )


def _storage_summary(root: Path, used_bytes: int) -> AdminStorageSummary:
    root = Path(root)
    exists = root.exists()
    disk_path = root if exists else root.parent
    while not disk_path.exists() and disk_path != disk_path.parent:
        disk_path = disk_path.parent
    try:
        usage = shutil.disk_usage(disk_path)
    except OSError:
        disk_total = disk_used = disk_free = 0
    else:
        disk_total = usage.total
        disk_used = usage.used
        disk_free = usage.free
    return AdminStorageSummary(
        root=str(root),
        exists=exists,
        used_bytes=used_bytes,
        disk_total_bytes=disk_total,
        disk_used_bytes=disk_used,
        disk_free_bytes=disk_free,
    )


def _service_health(
    db: Session,
    settings: Settings,
    worker_stats: dict[str, Any] | None,
    worker_error: str | None,
) -> list[AdminServiceHealth]:
    return [
        _database_health(db),
        _redis_health(settings),
        _worker_health(worker_stats, worker_error),
    ]


def _database_health(db: Session) -> AdminServiceHealth:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        return AdminServiceHealth(name="PostgreSQL", status="down", detail=str(exc))
    return AdminServiceHealth(name="PostgreSQL", status="ok")


def _redis_health(settings: Settings) -> AdminServiceHealth:
    broker_url = settings.celery_broker_url
    if not broker_url.startswith(("redis://", "rediss://")):
        return AdminServiceHealth(
            name="Redis", status="unknown", detail="Broker is not Redis in this environment"
        )
    try:
        client = redis.Redis.from_url(
            broker_url, socket_connect_timeout=0.5, socket_timeout=0.5
        )
        client.ping()
    except Exception as exc:
        return AdminServiceHealth(name="Redis", status="down", detail=str(exc))
    return AdminServiceHealth(name="Redis", status="ok")


def _inspect_worker_stats() -> tuple[dict[str, Any] | None, str | None]:
    try:
        from worker.celery_app import celery_app

        return celery_app.control.inspect(timeout=2.0).stats() or {}, None
    except Exception as exc:
        return None, str(exc)


def _worker_health(
    worker_stats: dict[str, Any] | None,
    worker_error: str | None,
) -> AdminServiceHealth:
    if worker_error:
        return AdminServiceHealth(name="Worker", status="down", detail=worker_error)
    if not worker_stats:
        return AdminServiceHealth(
            name="Worker", status="warning", detail="No response from Celery workers (pipeline-worker runs only with the pipelines profile)"
        )
    return AdminServiceHealth(
        name="Worker", status="ok", detail=f"{len(worker_stats)} worker(s)"
    )


def _worker_capacity(
    settings: Settings,
    worker_stats: dict[str, Any] | None,
) -> dict[str, int]:
    fallback_concurrency = max(1, settings.orchestrator_worker_concurrency)
    if not worker_stats:
        return {
            "worker_replicas": 0,
            "worker_concurrency": fallback_concurrency,
            "processing_capacity": 0,
        }

    worker_replicas = len(worker_stats)
    capacities = []
    for stats in worker_stats.values():
        pool = stats.get("pool") or {}
        raw_capacity = pool.get("max-concurrency") or pool.get("max_concurrency")
        try:
            capacities.append(max(1, int(raw_capacity)))
        except (TypeError, ValueError):
            capacities.append(fallback_concurrency)

    return {
        "worker_replicas": worker_replicas,
        "worker_concurrency": max(capacities) if capacities else fallback_concurrency,
        "processing_capacity": sum(capacities),
    }


def _dashboard_alerts(
    queue: AdminQueueSummary,
    storage: AdminStorageSummary,
    services: list[AdminServiceHealth],
) -> list[str]:
    alerts = []
    if queue.failed:
        alerts.append(f"{queue.failed} failed step attempt(s) require review")
    if queue.queued:
        alerts.append(f"{queue.queued} step attempt(s) waiting in the queue")
    if (
        storage.disk_total_bytes
        and storage.disk_free_bytes / storage.disk_total_bytes < 0.1
    ):
        alerts.append("Less than 10% of disk space is free")
    for service in services:
        if service.status in {"down", "warning"}:
            alerts.append(f"{service.name}: {service.detail or service.status}")
    return alerts
