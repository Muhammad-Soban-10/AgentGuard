"""append-only audit records and export manifests

Spec §8.5 / FR-039 (append-only audit trail for privileged actions and
evidence access) and FR-040 / §5.4 (exports carry a manifest with schema
version, record counts and hashes).

`export_jobs.manifest` is added nullable and left NULL for any pre-existing
row: a manifest attests to the exact bytes of a specific export, so
back-filling one for an export produced before manifests existed would mean
re-rendering it and asserting a hash over content the original consumer
never received. A NULL manifest honestly means "produced before manifests
were recorded".

Revision ID: e1a7c4b2f091
Revises: d3bfa1ac426f
Create Date: 2026-09-16 00:00:00.000000

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e1a7c4b2f091"
down_revision: str | None = "d3bfa1ac426f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_records",
        sa.Column("actor", sa.String(length=255), nullable=False),
        sa.Column("actor_email", sa.String(length=320), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=False),
        sa.Column("target_id", sa.String(length=64), nullable=True),
        sa.Column("result", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=512), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("correlation_id", sa.String(length=64), nullable=True),
        sa.Column("change_summary", sa.JSON(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_record_id", sa.String(length=255), nullable=True),
        sa.Column("evidence_refs", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_audit_records_organization_id"),
        "audit_records",
        ["organization_id"],
        unique=False,
    )
    op.create_index(op.f("ix_audit_records_action"), "audit_records", ["action"], unique=False)
    op.create_index(op.f("ix_audit_records_result"), "audit_records", ["result"], unique=False)
    # The three composite indexes matching an auditor's real access patterns
    # (see `AuditRecord.__table_args__`).
    op.create_index(
        "ix_audit_records_org_created",
        "audit_records",
        ["organization_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_audit_records_target",
        "audit_records",
        ["organization_id", "target_type", "target_id"],
        unique=False,
    )
    op.create_index(
        "ix_audit_records_correlation",
        "audit_records",
        ["organization_id", "correlation_id"],
        unique=False,
    )

    op.add_column("export_jobs", sa.Column("manifest", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("export_jobs", "manifest")
    op.drop_index("ix_audit_records_correlation", table_name="audit_records")
    op.drop_index("ix_audit_records_target", table_name="audit_records")
    op.drop_index("ix_audit_records_org_created", table_name="audit_records")
    op.drop_index(op.f("ix_audit_records_result"), table_name="audit_records")
    op.drop_index(op.f("ix_audit_records_action"), table_name="audit_records")
    op.drop_index(op.f("ix_audit_records_organization_id"), table_name="audit_records")
    op.drop_table("audit_records")
