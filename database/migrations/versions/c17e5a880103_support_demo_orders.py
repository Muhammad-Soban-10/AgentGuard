"""Fictional orders used by the local support agent."""

import sqlalchemy as sa
from alembic import op

revision = "c17e5a880103"
down_revision = "e1a7c4b2f091"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "support_demo_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False, unique=True),
        sa.Column("approval_id", sa.Uuid(), unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("refunded_cents", sa.Integer(), nullable=False),
        sa.Column("destination", sa.String(32), nullable=False),
        sa.Column("decisions", sa.JSON(), nullable=False),
        sa.CheckConstraint("amount_cents > 0 AND refunded_cents IN (0, amount_cents)"),
    )
    op.create_index(
        "ix_support_demo_orders_organization_id", "support_demo_orders", ["organization_id"]
    )


def downgrade() -> None:
    op.drop_table("support_demo_orders")
