"""drop the legacy ``studies`` model (stage 3 of docs/data-model.md 10.1, card LEGACY-01)

Numbering: 0014 was reserved for this stage when migration 0015 (sign-in throttle index,
card SEC-01) shipped first. Alembic orders revisions by ``down_revision`` only, so this
revision follows 0015: the chain is ... 0012 -> 0013 -> 0015 -> 0014 (head).

Upgrade drops exactly what stage 3 lists:

* the tables ``processing_jobs`` and ``studies`` and the PostgreSQL type ``studystatus``;
* the ``study_id`` columns of ``audit_events``, ``notifications`` and ``share_links``
  (with their indexes and foreign keys);
* ``cases.legacy_study_id`` (unique constraint and foreign key),
  ``step_runs.legacy_job_id`` (unique constraint and foreign key) and
  ``pipeline_runs.legacy_clinical_review_status`` (with its CHECK);
* the keys ``original_filename`` and ``bids_subject_id`` of ``cases.legacy_attributes``.

It also applies owner decision 6 of docs/data-model.md section 12: in the details of the
legacy ``study_uploaded`` audit events the upload file name (``filename``) and the subject
label derived from it (``bids_subject_id``) are replaced by the fixed placeholder
``[redacted]``. The events themselves stay. For the same reason the ``message`` of every
notification of a legacy study (``study_id`` set, or linked to a case with
``deployment_profile = 'legacy'``) is replaced by a generic text per event type, because
the legacy notifications named the study by its upload file name ("Study <file name>
finished ..."). Titles, recipients, dates and read state stay.

Nothing else changes. In particular no case, run or file is deleted here: cases that came
from legacy studies keep ``deployment_profile = 'legacy'`` and their runs keep
``pipeline_id = 'legacy'``. Those two markers survive this migration and are what the
explicit, audited operator command ``python -m app.cli.purge_legacy_cases`` uses to find
and delete them (docs/deployment.md).

Downgrade recreates the dropped tables, columns, indexes and constraints with the shapes
and names they had at 0013/0015, **empty**: legacy rows, the removed
``legacy_attributes`` keys and the redacted audit details and notification texts are not
restored. The way back with data is the restore of the
backup taken before upgrading (docs/operations/backup-restore.md). Going further down
(0012 and below) on a database that still holds unpurged legacy cases is not supported
either, because 0012's downgrade rebuilds ``studies`` rows from data this revision
removed; restore the backup instead.

Revision ID: 0014_drop_legacy
Revises: 0015_audit_events_login_index
Create Date: 2026-11-30
"""

from __future__ import annotations

import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0014_drop_legacy"
down_revision = "0015_audit_events_login_index"
branch_labels = None
depends_on = None

LINKED_TABLES = ("audit_events", "notifications", "share_links")
REMOVED_ATTRIBUTES = ("original_filename", "bids_subject_id")
STUDY_STATUSES = ("uploaded", "queued", "processing", "completed", "failed", "canceled")
REVIEW_STATUSES = ("technical_only", "reviewed", "validated")
REDACTED_EVENT = "study_uploaded"
REDACTED_DETAILS = ("filename", "bids_subject_id")
REDACTED = "[redacted]"
NOTIFICATION_TEXT_SQL = (
    "CASE event_type"
    " WHEN 'processing_completed' THEN 'A legacy study finished successfully.'"
    " WHEN 'processing_failed' THEN 'A legacy study finished with an error.'"
    " ELSE 'Notification of a legacy study (details redacted).' END"
)


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _redact_upload_events() -> None:
    """Owner decision 6: no upload file names in the legacy audit details."""
    bind = op.get_bind()
    rows = bind.execute(
        sa.text("SELECT id, details FROM audit_events WHERE event_type = :event"),
        {"event": REDACTED_EVENT},
    ).all()
    for event_id, details in rows:
        try:
            data = json.loads(details) if details else None
        except ValueError:
            data = None
        if not isinstance(data, dict):
            if details:  # not JSON: cannot tell where the name is, drop it all
                bind.execute(
                    sa.text("UPDATE audit_events SET details = :d WHERE id = :id"),
                    {"d": json.dumps({"redacted": True}), "id": event_id},
                )
            continue
        changed = False
        for key in REDACTED_DETAILS:
            if data.get(key) not in (None, REDACTED):
                data[key] = REDACTED
                changed = True
        if changed:
            bind.execute(
                sa.text("UPDATE audit_events SET details = :d WHERE id = :id"),
                {"d": json.dumps(data), "id": event_id},
            )


def _redact_legacy_notifications() -> None:
    """Owner decision 6: legacy notification texts carried the upload file name."""
    op.execute(
        "UPDATE notifications SET message = "
        + NOTIFICATION_TEXT_SQL
        + " WHERE study_id IS NOT NULL OR case_id IN"
        " (SELECT id FROM cases WHERE deployment_profile = 'legacy')"
    )


def upgrade() -> None:
    _redact_upload_events()
    _redact_legacy_notifications()

    op.drop_constraint("uq_step_runs_legacy_job_id", "step_runs", type_="unique")
    op.drop_constraint(
        "fk_step_runs_legacy_job_id_processing_jobs", "step_runs", type_="foreignkey"
    )
    op.drop_column("step_runs", "legacy_job_id")

    op.drop_constraint("uq_cases_legacy_study_id", "cases", type_="unique")
    op.drop_constraint("fk_cases_legacy_study_id_studies", "cases", type_="foreignkey")
    op.drop_column("cases", "legacy_study_id")

    op.drop_constraint(
        "ck_pipeline_runs_legacy_clinical_review_status", "pipeline_runs", type_="check"
    )
    op.drop_column("pipeline_runs", "legacy_clinical_review_status")

    for table in LINKED_TABLES:
        # The foreign key goes with the column.
        op.drop_index(f"ix_{table}_study_id", table_name=table)
        op.drop_column(table, "study_id")

    op.drop_table("processing_jobs")
    op.drop_table("studies")
    if _is_postgresql():
        op.execute("DROP TYPE IF EXISTS studystatus")
        removed = " - ".join(f"'{key}'" for key in REMOVED_ATTRIBUTES)
        op.execute(
            "UPDATE cases SET legacy_attributes = legacy_attributes - "
            + removed
            + " WHERE legacy_attributes IS NOT NULL AND jsonb_typeof(legacy_attributes)"
            " = 'object'"
        )


def downgrade() -> None:
    """Structure only (see the module docstring): every recreated table and column is
    empty, nullable columns are NULL."""
    if _is_postgresql():
        status = postgresql.ENUM(*STUDY_STATUSES, name="studystatus", create_type=False)
        status.create(op.get_bind(), checkfirst=True)
    else:
        status = sa.Enum(*STUDY_STATUSES, name="studystatus")
    op.create_table(
        "studies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("original_filename", sa.String(length=512), nullable=False),
        sa.Column("stored_path", sa.Text(), nullable=False),
        sa.Column("output_path", sa.Text()),
        sa.Column("pdf_path", sa.Text()),
        sa.Column("status", status, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("processing_started_at", sa.DateTime()),
        sa.Column("processing_finished_at", sa.DateTime()),
        sa.Column("error_message", sa.Text()),
        sa.Column("processor_name", sa.String(length=255)),
        sa.Column("processor_version", sa.String(length=100)),
        sa.Column("file_size", sa.BigInteger()),
        sa.Column("checksum", sa.String(length=128)),
        sa.Column("output_zip_path", sa.Text()),
        sa.Column("bids_subject_id", sa.String(length=128)),
        sa.Column("processor_backend", sa.String(length=100)),
        sa.Column("container_image", sa.String(length=255)),
        sa.Column("bids_path", sa.Text()),
        sa.Column("preproc_output_path", sa.Text()),
        sa.Column("rendered_png_dir", sa.Text()),
        sa.Column("processing_warnings", sa.Text()),
        sa.Column("owner_user_id", sa.Uuid(), nullable=False),
        sa.Column("deleted_at", sa.DateTime()),
        sa.Column("clinical_review_status", sa.String(length=50), nullable=False),
        sa.Column("keep_forever", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name="fk_studies_owner_user_id_users"
        ),
    )
    op.create_index("ix_studies_owner_user_id", "studies", ["owner_user_id"])

    op.create_table(
        "processing_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("study_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False),
        sa.Column("queued_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("worker_name", sa.String(length=255)),
        sa.Column("exit_code", sa.Integer()),
        sa.Column("log_path", sa.Text()),
        sa.Column("error_message", sa.Text()),
        sa.Column("celery_task_id", sa.String(length=255)),
        sa.Column("cancel_requested_at", sa.DateTime()),
        sa.ForeignKeyConstraint(
            ["study_id"], ["studies.id"], name="processing_jobs_study_id_fkey"
        ),
    )
    op.create_index("ix_processing_jobs_study_id", "processing_jobs", ["study_id"])
    op.create_index(
        "ix_processing_jobs_celery_task_id", "processing_jobs", ["celery_task_id"]
    )

    for table in LINKED_TABLES:
        op.add_column(table, sa.Column("study_id", sa.Uuid(), nullable=True))
        op.create_foreign_key(
            f"{table}_study_id_fkey", table, "studies", ["study_id"], ["id"]
        )
        op.create_index(f"ix_{table}_study_id", table, ["study_id"])

    op.add_column(
        "pipeline_runs",
        sa.Column("legacy_clinical_review_status", sa.String(length=32)),
    )
    op.create_check_constraint(
        "ck_pipeline_runs_legacy_clinical_review_status",
        "pipeline_runs",
        "legacy_clinical_review_status IN ("
        + ", ".join(f"'{v}'" for v in REVIEW_STATUSES)
        + ")",
    )

    op.add_column("cases", sa.Column("legacy_study_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_cases_legacy_study_id_studies",
        "cases",
        "studies",
        ["legacy_study_id"],
        ["id"],
    )
    op.create_unique_constraint(
        "uq_cases_legacy_study_id", "cases", ["legacy_study_id"]
    )

    op.add_column("step_runs", sa.Column("legacy_job_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_step_runs_legacy_job_id_processing_jobs",
        "step_runs",
        "processing_jobs",
        ["legacy_job_id"],
        ["id"],
    )
    op.create_unique_constraint(
        "uq_step_runs_legacy_job_id", "step_runs", ["legacy_job_id"]
    )
