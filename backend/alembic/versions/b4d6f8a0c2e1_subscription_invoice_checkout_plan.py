"""keep a checkout's plan on its invoice until it is paid

Revision ID: b4d6f8a0c2e1
Revises: a1c3e5f7b9d2
Create Date: 2026-11-30

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "b4d6f8a0c2e1"
down_revision: str | None = "a1c3e5f7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Both types already exist for the subscriptions table.
    plan = postgresql.ENUM(name="subscription_plan", create_type=False)
    interval = postgresql.ENUM(name="billing_interval", create_type=False)
    op.add_column("subscription_invoices", sa.Column("plan", plan, nullable=True))
    op.add_column("subscription_invoices", sa.Column("interval", interval, nullable=True))


def downgrade() -> None:
    op.drop_column("subscription_invoices", "interval")
    op.drop_column("subscription_invoices", "plan")
