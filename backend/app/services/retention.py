"""Retention policy over cases (docs/data-model.md section 6, "retention" row).

Candidates are non-deleted cases with ``keep_forever = false``, created before the
cut-off, with no active run. Deletion is a soft delete of the case plus removal of its
files (the case directory below ``STORAGE_ROOT``).
"""

from __future__ import annotations

import logging

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.case import Case
from app.models.pipeline_run import ACTIVE_STATUSES, PipelineRun
from app.services.audit import record_event
from app.services.storage import LocalStudyStorage


log = logging.getLogger(__name__)

NO_RUN_STATUS = "no_run"


@dataclass(frozen=True)
class RetentionCandidate:
    id: UUID
    # Status of the case's latest run, or ``no_run`` for a case without runs.
    status: str
    created_at: datetime


@dataclass(frozen=True)
class RetentionResult:
    dry_run: bool
    retention_days: int
    cutoff: datetime
    candidates: list[RetentionCandidate]
    deleted: list[RetentionCandidate]


def apply_retention_policy(
    db: Session,
    storage: LocalStudyStorage,
    retention_days: int,
    *,
    dry_run: bool = True,
    now: datetime | None = None,
) -> RetentionResult:
    if retention_days < 1:
        raise ValueError("retention_days must be greater than or equal to 1")

    if now is not None and now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    now = now or datetime.utcnow()
    cutoff = now - timedelta(days=retention_days)
    active_cases = select(PipelineRun.case_id).where(
        PipelineRun.status.in_(ACTIVE_STATUSES)
    )
    cases = list(
        db.scalars(
            select(Case)
            .where(
                Case.deleted_at.is_(None),
                Case.keep_forever.is_(False),
                Case.created_at <= cutoff.replace(tzinfo=timezone.utc),
                Case.id.not_in(active_cases),
            )
            .order_by(Case.created_at.asc())
        )
    )
    statuses = _latest_run_status(db, [case.id for case in cases])
    candidates = [
        RetentionCandidate(
            id=case.id,
            status=statuses.get(case.id, NO_RUN_STATUS),
            created_at=case.created_at,
        )
        for case in cases
    ]

    if dry_run:
        return RetentionResult(
            dry_run=True,
            retention_days=retention_days,
            cutoff=cutoff,
            candidates=candidates,
            deleted=[],
        )

    deleted_at = now.replace(tzinfo=timezone.utc)
    for case, candidate in zip(cases, candidates):
        case.deleted_at = deleted_at
        record_event(
            db,
            "case_retention_deleted",
            details={
                "status": candidate.status,
                "retention_days": retention_days,
                "cutoff": cutoff.isoformat(),
                "physical_delete": True,
            },
            actor="system/retention",
            case_id=case.id,
        )
    db.commit()

    for case in cases:
        try:
            storage.remove_case_store(case.id)
        except (OSError, ValueError):
            log.exception("Could not remove the files of case %s", case.id)

    return RetentionResult(
        dry_run=False,
        retention_days=retention_days,
        cutoff=cutoff,
        candidates=candidates,
        deleted=candidates,
    )


def _latest_run_status(db: Session, case_ids: list[UUID]) -> dict[UUID, str]:
    if not case_ids:
        return {}
    ranked = (
        select(
            PipelineRun.case_id,
            PipelineRun.status,
            func.row_number()
            .over(
                partition_by=PipelineRun.case_id,
                order_by=(PipelineRun.created_at.desc(), PipelineRun.id.desc()),
            )
            .label("rn"),
        )
        .where(PipelineRun.case_id.in_(case_ids))
        .subquery()
    )
    return {
        case_id: status
        for case_id, status in db.execute(
            select(ranked.c.case_id, ranked.c.status).where(ranked.c.rn == 1)
        )
    }
