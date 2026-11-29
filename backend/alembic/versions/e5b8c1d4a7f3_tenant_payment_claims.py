"""Short code type, till store number and tenant-submitted payment codes.

Existing organisations become `paybill`, which is how every prompt has been sent
until now, so applying this changes no behaviour.

Revision ID: e5b8c1d4a7f3
Revises: c7d1a9e4b2f8
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision = "e5b8c1d4a7f3"
down_revision = "c7d1a9e4b2f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "organizations",
        sa.Column("mpesa_shortcode_type", sa.String(8), nullable=False, server_default="paybill"),
    )
    op.add_column("organizations", sa.Column("mpesa_store_number", sa.String(16), nullable=True))
    op.add_column("payments", sa.Column("claimed_code", sa.String(16), nullable=True))
    op.create_index("ix_payments_claimed_code", "payments", ["claimed_code"])


def downgrade() -> None:
    op.drop_index("ix_payments_claimed_code", table_name="payments")
    op.drop_column("payments", "claimed_code")
    op.drop_column("organizations", "mpesa_store_number")
    op.drop_column("organizations", "mpesa_shortcode_type")
