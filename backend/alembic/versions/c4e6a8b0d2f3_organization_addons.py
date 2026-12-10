"""add-ons staff switch on for a customer, billed at renewal

Revision ID: c4e6a8b0d2f3
Revises: a2c4e6f8b0d1
Create Date: 2026-12-10

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op
from app.core.rls import PHASE_14_ORG_SCOPED_TABLES, disable_table_statements, enable_table_statements

revision: str = "c4e6a8b0d2f3"
down_revision: str | None = "a2c4e6f8b0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "organization_addons",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "organization_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("addon", sa.String(32), nullable=False),
        sa.Column("monthly_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("started_on", sa.Date(), nullable=False),
        sa.Column("ended_on", sa.Date(), nullable=True),
        sa.Column(
            "added_by_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_organization_addons_organization_id", "organization_addons", ["organization_id"])
    op.create_index(
        "uq_organization_addons_active",
        "organization_addons",
        ["organization_id", "addon"],
        unique=True,
        postgresql_where=sa.text("ended_on IS NULL"),
    )
    for statement in enable_table_statements(PHASE_14_ORG_SCOPED_TABLES):
        op.execute(statement)


def downgrade() -> None:
    for statement in disable_table_statements(PHASE_14_ORG_SCOPED_TABLES):
        op.execute(statement)
    op.drop_index("uq_organization_addons_active", table_name="organization_addons")
    op.drop_index("ix_organization_addons_organization_id", table_name="organization_addons")
    op.drop_table("organization_addons")
