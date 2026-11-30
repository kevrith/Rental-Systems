"""store each account's paid-until date

Revision ID: e7a9c1d3b5f2
Revises: b4d6f8a0c2e1
Create Date: 2026-12-01

Existing accounts are filled in from what they have today, so that nobody who
can write loses that on the day this runs.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "e7a9c1d3b5f2"
down_revision: str | None = "b4d6f8a0c2e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TODAY = "(now() AT TIME ZONE 'Africa/Nairobi')::date"
_TRIAL_END = "(trial_ends_at AT TIME ZONE 'Africa/Nairobi')::date"

# A subscription counts as paying only once money has arrived for it.
_PAID_SUBSCRIPTION = """
    FROM subscriptions s
    WHERE s.organization_id = o.id
      AND EXISTS (SELECT 1 FROM subscription_invoices i
                  WHERE i.subscription_id = s.id AND i.status = 'PAID')
"""


def upgrade() -> None:
    source = postgresql.ENUM("TRIAL", "PAYMENT", "GIFT", name="access_source")
    source.create(op.get_bind(), checkfirst=True)
    column_type = postgresql.ENUM(name="access_source", create_type=False)
    op.add_column(
        "organizations", sa.Column("access_source", column_type, server_default="TRIAL", nullable=False)
    )
    op.add_column("organizations", sa.Column("access_until", sa.Date(), nullable=True))
    op.add_column(
        "organizations", sa.Column("access_grace_days", sa.Integer(), server_default="0", nullable=False)
    )

    # Lowest precedence first; each later statement overrides the earlier ones.
    # Moved off the trial by hand and never paid: no end today, so no end now.
    op.execute(
        "UPDATE organizations SET access_source = 'GIFT', access_until = NULL"
        " WHERE subscription_plan <> 'TRIAL'"
    )
    op.execute(
        f"UPDATE organizations SET access_source = 'TRIAL', access_until = {_TRIAL_END}"
        " WHERE subscription_plan = 'TRIAL'"
    )
    # Paying. A renewal the biller has not got to yet keeps writing.
    op.execute(
        f"""
        UPDATE organizations o SET
            access_source = 'PAYMENT',
            access_until = (SELECT CASE WHEN s.status = 'CANCELLED' THEN s.current_period_end
                                        ELSE GREATEST(s.current_period_end, {_TODAY} - 1) END
                            {_PAID_SUBSCRIPTION} LIMIT 1),
            access_grace_days = (SELECT CASE WHEN s.status = 'CANCELLED' THEN 0 ELSE 7 END
                                 {_PAID_SUBSCRIPTION} LIMIT 1)
        WHERE EXISTS (SELECT 1 {_PAID_SUBSCRIPTION})
        """
    )
    # Locked for non-payment stays read-only. A lock with no payment behind it
    # came from an unfinished checkout and is deliberately not carried over.
    op.execute(
        f"""
        UPDATE organizations o SET
            access_source = 'PAYMENT',
            access_until = (o.subscription_lapsed_at AT TIME ZONE 'Africa/Nairobi')::date - 1,
            access_grace_days = 0
        WHERE o.subscription_lapsed_at IS NOT NULL AND EXISTS (SELECT 1 {_PAID_SUBSCRIPTION})
        """
    )
    op.execute(
        "UPDATE organizations SET access_source = 'GIFT', access_until = NULL, access_grace_days = 0"
        " WHERE id IN (SELECT organization_id FROM users WHERE is_platform_staff)"
    )


def downgrade() -> None:
    op.drop_column("organizations", "access_grace_days")
    op.drop_column("organizations", "access_until")
    op.drop_column("organizations", "access_source")
    postgresql.ENUM(name="access_source").drop(op.get_bind(), checkfirst=True)
