"""Rows of one case with a finished run and every dependent row, for tests.

``legacy=True`` builds the shape migrations 0011/0012 back-filled from a legacy study
(``deployment_profile = 'legacy'``, a run of the ``legacy`` pipeline, a ``legacy`` slot,
``legacy`` artefacts and a ``legacy-technical`` report); otherwise a /api/v1 case of the
``research-public`` profile. Files are written below ``<storage_root>/<case id>``.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from app.models import (
    Artifact,
    AuditEvent,
    Case,
    InputFile,
    Notification,
    PipelineRun,
    Report,
    RunInput,
    RunSlot,
    ShareLink,
    StepRun,
)
from app.models._common import utcnow

SHA = "a" * 64
IMAGE = "registry.example.org/team/step@sha256:" + "b" * 64


@dataclass
class CaseRows:
    case_id: uuid.UUID
    run_id: uuid.UUID
    step_ids: list[uuid.UUID]
    report_id: uuid.UUID
    share_link_id: uuid.UUID
    notification_id: uuid.UUID
    audit_event_id: uuid.UUID
    case_dir: Path


def make_case_rows(
    db,
    owner_id: uuid.UUID,
    storage_root: Path,
    *,
    legacy: bool,
    run_status: str = "succeeded",
    keep_forever: bool = False,
) -> CaseRows:
    now = utcnow()
    case = Case(
        owner_user_id=owner_id,
        deployment_profile="legacy" if legacy else "research-public",
        keep_forever=keep_forever,
        legacy_attributes={"processor_backend": "dummy"} if legacy else None,
    )
    db.add(case)
    db.flush()
    case_dir = storage_root / str(case.id)
    for relative in (
        "input/original/upload.nii.gz" if legacy else "rawdata/ct.nii.gz",
        "output/report.pdf" if legacy else "runs/report.pdf",
    ):
        path = case_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic")

    input_file = InputFile(
        case_id=case.id,
        role="legacy_upload" if legacy else "ct",
        artefact_type="legacy_upload" if legacy else "ct_native",
        storage_path=f"{case.id}/input" if legacy else f"{case.id}/rawdata/ct.nii.gz",
        sha256=None if legacy else SHA,
        size_bytes=None if legacy else 9,
        uploaded_by_user_id=owner_id,
    )
    db.add(input_file)
    finished = run_status in ("succeeded", "failed", "canceled")
    run = PipelineRun(
        case_id=case.id,
        created_by_user_id=owner_id,
        pipeline_id="legacy" if legacy else "stroke-lnm",
        pipeline_version="0.0.0" if legacy else "1.0.0",
        pipeline_sha256=None if legacy else SHA,
        platform_version="legacy" if legacy else "1.0",
        artefact_types_version="legacy" if legacy else "1.0",
        input_set="legacy-single-file" if legacy else "ct-only",
        seed=0,
        status=run_status,
        started_at=now,
        finished_at=now if finished else None,
        accounting_submitted_by=f"user:{owner_id}",
        accounting_submit_as="service-account",
        failure_code=("legacy_failure" if legacy else "step_failed")
        if run_status == "failed"
        else None,
    )
    db.add(run)
    db.flush()
    db.add(
        RunInput(
            pipeline_run_id=run.id, role=input_file.role, input_file_id=input_file.id
        )
    )
    slot = RunSlot(
        pipeline_run_id=run.id,
        slot="legacy" if legacy else "normalise",
        position=0,
        optional=False,
        status="selected",
        implementation_id="dummy" if legacy else "synthetic-stub",
        step_name="legacy-dummy" if legacy else "normalise-stub",
        step_version="0.0.0" if legacy else "1.0.0",
        image=None if legacy else IMAGE,
        stub=True,
        chosen_by="deployment_default" if legacy else "pipeline_default",
        effective_parameters={},
    )
    db.add(slot)
    db.flush()
    # A failed first attempt, then the attempt that carries the run's final state.
    steps = []
    for attempt, status in ((1, "failed"), (2, run_status)):
        step_finished = status in ("succeeded", "failed", "canceled")
        step = StepRun(
            pipeline_run_id=run.id,
            run_slot_id=slot.id,
            attempt=attempt,
            trigger="initial" if attempt == 1 else "user_resume",
            status=status,
            outcome=status if step_finished else None,
            executor="subprocess",
            runtime="none",
            queued_at=now - timedelta(minutes=10 - attempt),
            finished_at=now if step_finished else None,
            failure_code="step_failed" if status == "failed" else None,
            failure_message="synthetic failure" if status == "failed" else None,
        )
        db.add(step)
        db.flush()
        steps.append(step)
    if run_status == "failed":
        run.failed_step_run_id = steps[-1].id
    pdf = Artifact(
        case_id=case.id,
        pipeline_run_id=run.id,
        step_run_id=steps[-1].id,
        origin="legacy" if legacy else "step",
        port="technical_report" if legacy else "report",
        artefact_type="legacy_technical_report_pdf" if legacy else "report_pdf",
        storage_path=f"{case.id}/output/report.pdf"
        if legacy
        else f"{case.id}/runs/report.pdf",
        sha256=None if legacy else SHA,
        size_bytes=None if legacy else 9,
        synthetic=True,
    )
    db.add(pdf)
    db.flush()
    json_artifact = None
    if not legacy:
        json_artifact = Artifact(
            case_id=case.id,
            pipeline_run_id=run.id,
            step_run_id=steps[-1].id,
            origin="step",
            port="report_json",
            artefact_type="report_json",
            storage_path=f"{case.id}/runs/report.json",
            sha256=SHA,
            size_bytes=2,
            synthetic=True,
        )
        db.add(json_artifact)
        db.flush()
    report = Report(
        case_id=case.id,
        pipeline_run_id=run.id,
        step_run_id=steps[-1].id,
        pdf_artifact_id=pdf.id,
        json_artifact_id=json_artifact.id if json_artifact else None,
        template="legacy-technical" if legacy else "research",
        language="es" if legacy else "en",
        content_sha256=None if legacy else SHA,
    )
    db.add(report)
    db.flush()
    link = ShareLink(
        case_id=case.id,
        report_id=report.id,
        created_by_user_id=owner_id,
        token_hash=uuid.uuid4().hex * 2,
        expires_at=now.replace(tzinfo=None) + timedelta(days=1),
    )
    note = Notification(
        recipient_user_id=owner_id,
        case_id=case.id,
        pipeline_run_id=run.id,
        event_type="processing_completed",
        title="t",
        message="m",
        email_status="disabled",
    )
    event = AuditEvent(
        case_id=case.id,
        pipeline_run_id=run.id,
        event_type="run_succeeded",
        details=json.dumps({}),
        actor="system/test",
    )
    db.add_all([link, note, event])
    db.commit()
    return CaseRows(
        case_id=case.id,
        run_id=run.id,
        step_ids=[step.id for step in steps],
        report_id=report.id,
        share_link_id=link.id,
        notification_id=note.id,
        audit_event_id=event.id,
        case_dir=case_dir,
    )
