"""Record which sign-in sessions were finished with a passkey.

The admin area only accepts those. Existing sessions start unverified, so staff
signed in when this is applied set up or use a passkey before going on.

Revision ID: a1c3e5f7b9d2
Revises: e5b8c1d4a7f3
Create Date: 2026-11-30
"""

import sqlalchemy as sa
from alembic import op

revision = "a1c3e5f7b9d2"
down_revision = "e5b8c1d4a7f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_sessions", sa.Column("passkey_verified_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("user_sessions", "passkey_verified_at")
