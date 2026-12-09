"""keep payments recorded by hand beside the ones made through Paystack

Revision ID: a2c4e6f8b0d1
Revises: f1b3d5a7c9e4
Create Date: 2026-12-09

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "a2c4e6f8b0d1"
down_revision: str | None = "f1b3d5a7c9e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_COLUMNS = (
    "source",
    "method",
    "external_reference",
    "received_on",
    "recorded_by_id",
    "voided_at",
    "void_reason",
    "prior_access",
)


def upgrade() -> None:
    # An enum value cannot be added and used in one transaction.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE subscription_invoice_status ADD VALUE IF NOT EXISTS 'VOID'")

    op.add_column(
        "subscription_invoices",
        sa.Column("source", sa.String(16), nullable=False, server_default="paystack"),
    )
    op.add_column("subscription_invoices", sa.Column("method", sa.String(16), nullable=True))
    op.add_column("subscription_invoices", sa.Column("external_reference", sa.String(64), nullable=True))
    op.add_column("subscription_invoices", sa.Column("received_on", sa.Date(), nullable=True))
    op.add_column(
        "subscription_invoices",
        sa.Column(
            "recorded_by_id",
            sa.UUID(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("subscription_invoices", sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("subscription_invoices", sa.Column("void_reason", sa.Text(), nullable=True))
    op.add_column("subscription_invoices", sa.Column("prior_access", postgresql.JSONB(), nullable=True))
    op.create_index(
        "ix_subscription_invoices_direct_reference",
        "subscription_invoices",
        ["external_reference"],
        unique=True,
        postgresql_where=sa.text("source = 'direct' AND status <> 'VOID'"),
    )


def downgrade() -> None:
    op.drop_index("ix_subscription_invoices_direct_reference", table_name="subscription_invoices")
    for column in reversed(NEW_COLUMNS):
        op.drop_column("subscription_invoices", column)
    # The enum value stays: Postgres cannot drop one, and an unused value is harmless.
