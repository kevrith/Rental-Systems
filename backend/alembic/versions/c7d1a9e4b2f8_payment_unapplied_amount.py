"""Record money paid in advance on each payment.

Existing payments start at zero, so applying this migration changes no balance.
`scripts/fix_carried_forward_balances.py` fills in historical advances once the
before-and-after list has been approved.

Revision ID: c7d1a9e4b2f8
Revises: 78d3dba53bbd
Create Date: 2026-11-28
"""

import sqlalchemy as sa
from alembic import op

revision = "c7d1a9e4b2f8"
down_revision = "78d3dba53bbd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "payments",
        sa.Column("unapplied_amount", sa.Numeric(12, 2), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("payments", "unapplied_amount")
