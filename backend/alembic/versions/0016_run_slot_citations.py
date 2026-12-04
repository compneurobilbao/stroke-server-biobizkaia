"""run_slots.citations: copy of the step manifest's citations (card CITE-01, contract 1.3)

Contract 1.3 (ADR-0019) adds an optional ``citations`` list to step manifests, which the
orchestrator copies into the slot record of every run that selects the step
(``implementation.citations``, docs/contracts/provenance.md 3.1). Like ``upstream``
(0013), it is stored on ``run_slots`` so that the run provenance can be regenerated from
the database (docs/data-model.md section 8). Additive only: the column is nullable and
existing rows keep ``NULL`` (their steps declared no citations). The downgrade drops the
column; the citations are a copy of the manifests, which stay in the step images, so
nothing that cannot be rebuilt is lost.

Revision ID: 0016_run_slot_citations
Revises: 0014_drop_legacy
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016_run_slot_citations"
down_revision = "0014_drop_legacy"
branch_labels = None
depends_on = None

JSONB = postgresql.JSONB(none_as_null=True)


def upgrade() -> None:
    op.add_column("run_slots", sa.Column("citations", JSONB))


def downgrade() -> None:
    op.drop_column("run_slots", "citations")
