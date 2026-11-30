"""Delete the cases that came from the removed legacy ``studies`` flow (card LEGACY-01).

    python -m app.cli.purge_legacy_cases            # dry run: counts only, nothing changes
    python -m app.cli.purge_legacy_cases --dry-run  # the same, explicitly
    python -m app.cli.purge_legacy_cases --yes      # delete

A legacy case is a case with ``deployment_profile = 'legacy'`` or with a run of the
``legacy`` pipeline. Both markers were written by migrations 0011/0012 (back-filled
studies) and by the removed upload alias, survive migration 0014, and cannot be produced
by /api/v1 (which neither accepts the ``legacy`` profile nor creates ``legacy`` runs).

With ``--yes`` the command deletes, for those cases: share links, notifications, reports,
artefacts, step attempts, run slots and their bundle links, run inputs, runs, input files
and the case rows, then the case directories below ``STORAGE_ROOT``. Audit events are kept
(the audit trail is not rewritten) and detached from the deleted rows (``case_id`` and
``pipeline_run_id`` set to NULL). One ``legacy_cases_purged`` audit event records the
counts and the deleted case ids.

Rows first, files second (as ``services/retention.py``): the rows are deleted and committed
in one transaction (on any database error it rolls back and nothing changes), then the
case directories are removed one by one. A directory that cannot be removed is logged,
listed in ``directory_failures`` of the report, and the command exits with status 1; the
other directories are still removed. Because the rows are gone by then, the ids recorded
in the ``legacy_cases_purged`` audit events are the marker for the files: every run (dry
run included) reports, as ``leftover_directories``, the directories of previously purged
legacy cases that still exist and have no case row, and ``--yes`` removes them. Fix the
cause (permissions, a busy mount) and run ``--yes`` again. Running it again when nothing
is left changes nothing (idempotent).

It never runs inside a migration; the operator sequence is in docs/deployment.md.
The report is printed as JSON on standard output.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from app.models.artifact import Artifact, Report
from app.models.audit_event import AuditEvent
from app.models.case import Case, DeploymentProfile, InputFile
from app.models.notification import Notification
from app.models.pipeline_run import (
    ACTIVE_STATUSES,
    LEGACY_PIPELINE_ID,
    PipelineRun,
    RunInput,
    RunSlot,
    RunSlotBundle,
    StepRun,
)
from app.models.share_link import ShareLink
from app.services.audit import record_event
from app.services.storage import LocalStudyStorage

log = logging.getLogger(__name__)

AUDIT_EVENT = "legacy_cases_purged"
AUDIT_ACTOR = "system/purge-legacy-cases"


def legacy_case_ids(db: Session) -> list[UUID]:
    """Ids of the cases that came from legacy studies (see the module docstring)."""
    legacy_runs = select(PipelineRun.case_id).where(
        PipelineRun.pipeline_id == LEGACY_PIPELINE_ID
    )
    return list(
        db.scalars(
            select(Case.id)
            .where(
                or_(
                    Case.deployment_profile == DeploymentProfile.legacy.value,
                    Case.id.in_(legacy_runs),
                )
            )
            .order_by(Case.created_at, Case.id)
        )
    )


def leftover_directory_ids(db: Session, storage: LocalStudyStorage) -> list[UUID]:
    """Ids of earlier purged legacy cases whose directory still exists (no case row)."""
    purged: set[UUID] = set()
    for details in db.scalars(
        select(AuditEvent.details).where(AuditEvent.event_type == AUDIT_EVENT)
    ):
        try:
            ids = json.loads(details or "{}").get("case_ids") or []
        except (ValueError, AttributeError):
            continue
        for value in ids:
            try:
                purged.add(UUID(str(value)))
            except ValueError:
                continue
    if not purged:
        return []
    existing = set(db.scalars(select(Case.id).where(Case.id.in_(purged))))
    return sorted(
        case_id
        for case_id in purged - existing
        if storage.case_dir(case_id).exists()
    )


def _remove_directories(
    storage: LocalStudyStorage, case_ids: Sequence[UUID]
) -> tuple[int, list[dict]]:
    removed, failures = 0, []
    for case_id in case_ids:
        try:
            if storage.remove_case_store(case_id):
                removed += 1
        except (OSError, ValueError) as exc:
            log.exception("Could not remove the directory of legacy case %s", case_id)
            failures.append({"case_id": str(case_id), "error": str(exc)})
    return removed, failures


def _count(db: Session, model, *conditions) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def purge_legacy_cases(
    db: Session, storage: LocalStudyStorage, *, execute: bool = False
) -> dict:
    """Count (and with ``execute`` delete) the legacy cases; returns the report."""
    case_ids = legacy_case_ids(db)
    run_ids = (
        list(
            db.scalars(select(PipelineRun.id).where(PipelineRun.case_id.in_(case_ids)))
        )
        if case_ids
        else []
    )
    of_cases = (Case.id.in_(case_ids),)
    report_rows = or_(Report.case_id.in_(case_ids), Report.pipeline_run_id.in_(run_ids))
    report_ids = select(Report.id).where(report_rows)
    links = or_(ShareLink.case_id.in_(case_ids), ShareLink.report_id.in_(report_ids))
    notes = or_(
        Notification.case_id.in_(case_ids), Notification.pipeline_run_id.in_(run_ids)
    )
    events = or_(
        AuditEvent.case_id.in_(case_ids), AuditEvent.pipeline_run_id.in_(run_ids)
    )
    artefacts = or_(
        Artifact.case_id.in_(case_ids), Artifact.pipeline_run_id.in_(run_ids)
    )
    slot_ids = select(RunSlot.id).where(RunSlot.pipeline_run_id.in_(run_ids))
    directories = [
        case_id for case_id in case_ids if storage.case_dir(case_id).exists()
    ]
    counts = {
        "cases": len(case_ids),
        "cases_keep_forever": _count(db, Case, *of_cases, Case.keep_forever.is_(True)),
        "cases_deleted_at": _count(db, Case, *of_cases, Case.deleted_at.is_not(None)),
        "pipeline_runs": len(run_ids),
        "pipeline_runs_active": _count(
            db,
            PipelineRun,
            PipelineRun.id.in_(run_ids),
            PipelineRun.status.in_(ACTIVE_STATUSES),
        ),
        "step_runs": _count(db, StepRun, StepRun.pipeline_run_id.in_(run_ids)),
        "run_slots": _count(db, RunSlot, RunSlot.pipeline_run_id.in_(run_ids)),
        "run_inputs": _count(db, RunInput, RunInput.pipeline_run_id.in_(run_ids)),
        "input_files": _count(db, InputFile, InputFile.case_id.in_(case_ids)),
        "artifacts": _count(db, Artifact, artefacts),
        "reports": _count(db, Report, report_rows),
        "share_links": _count(db, ShareLink, links),
        "notifications": _count(db, Notification, notes),
        "audit_events_detached": _count(db, AuditEvent, events),
        "case_directories": len(directories),
    }
    leftovers = leftover_directory_ids(db, storage)
    result = {
        "dry_run": not execute,
        "counts": counts,
        "case_ids": [str(case_id) for case_id in case_ids],
        "leftover_directories": [str(case_id) for case_id in leftovers],
    }
    if not execute:
        return result
    if not case_ids:
        removed, failures = _remove_directories(storage, leftovers)
        result["case_directories_removed"] = removed
        result["directory_failures"] = failures
        return result

    def run(statement) -> None:
        db.execute(statement.execution_options(synchronize_session=False))

    try:
        run(delete(ShareLink).where(links))
        run(delete(Notification).where(notes))
        run(update(AuditEvent).where(events).values(case_id=None, pipeline_run_id=None))
        run(delete(Report).where(report_rows))
        run(
            update(PipelineRun)
            .where(PipelineRun.id.in_(run_ids))
            .values(failed_step_run_id=None)
        )
        artefact_ids = select(Artifact.id).where(artefacts)
        run(
            update(Artifact)
            .where(Artifact.supersedes_artifact_id.in_(artefact_ids))
            .values(supersedes_artifact_id=None)
        )
        run(delete(Artifact).where(artefacts))
        run(delete(StepRun).where(StepRun.pipeline_run_id.in_(run_ids)))
        run(delete(RunSlotBundle).where(RunSlotBundle.run_slot_id.in_(slot_ids)))
        run(delete(RunSlot).where(RunSlot.pipeline_run_id.in_(run_ids)))
        run(delete(RunInput).where(RunInput.pipeline_run_id.in_(run_ids)))
        run(delete(PipelineRun).where(PipelineRun.id.in_(run_ids)))
        run(delete(InputFile).where(InputFile.case_id.in_(case_ids)))
        run(delete(Case).where(Case.id.in_(case_ids)))
        record_event(
            db,
            AUDIT_EVENT,
            details={"counts": counts, "case_ids": result["case_ids"]},
            actor=AUDIT_ACTOR,
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    # Rows are committed; files are removed one by one, failures do not stop the rest.
    removed, failures = _remove_directories(storage, [*case_ids, *leftovers])
    result["case_directories_removed"] = removed
    result["directory_failures"] = failures
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Delete the cases that came from the removed legacy studies flow, with their "
            "runs, step attempts, artefacts, reports, share links, notifications and "
            "files. Dry run unless --yes is given."
        )
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Only count what would be deleted (the default).",
    )
    mode.add_argument(
        "--yes",
        action="store_true",
        help="Delete the rows and the case directories. Take a backup first.",
    )
    args = parser.parse_args(argv)

    from app.core.config import get_settings
    from app.db.session import SessionLocal

    settings = get_settings()
    db = SessionLocal()
    try:
        report = purge_legacy_cases(
            db, LocalStudyStorage(Path(settings.storage_root)), execute=args.yes
        )
    finally:
        db.close()
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 1 if report.get("directory_failures") else 0


if __name__ == "__main__":
    raise SystemExit(main())
