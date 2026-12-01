"""remember which renewal a customer was told about, and the amount

Revision ID: f1b3d5a7c9e4
Revises: e7a9c1d3b5f2
Create Date: 2026-12-01

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f1b3d5a7c9e4"
down_revision: str | None = "e7a9c1d3b5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("subscriptions", sa.Column("renewal_noticed_for", sa.Date(), nullable=True))
    op.add_column("subscriptions", sa.Column("renewal_noticed_amount", sa.Numeric(12, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("subscriptions", "renewal_noticed_amount")
    op.drop_column("subscriptions", "renewal_noticed_for")
