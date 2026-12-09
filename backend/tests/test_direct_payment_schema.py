"""Where a payment recorded by hand is kept.

The database, not the application, is what stops one M-PESA code being booked
twice, so that rule is tested against the real table. The migration is run on a
scratch database that already holds an old invoice.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from alembic import command
from alembic.config import Config
from app.core.access import today_nairobi
from app.core.config import settings
from app.models.organization import SubscriptionPlan
from app.models.subscription import (
    BillingInterval,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
)
from tests.billing_helpers import saved_card_org
from tests.conftest import Actor

BEFORE = "f1b3d5a7c9e4"


def _direct(subscription, reference: str | None, *, status=SubscriptionInvoiceStatus.PAID):
    today = today_nairobi()
    return SubscriptionInvoice(
        organization_id=subscription.organization_id,
        subscription_id=subscription.id,
        reference_code=f"SUB-{uuid.uuid4().hex[:8]}",
        period_start=today,
        period_end=today + timedelta(days=29),
        amount=Decimal("2000.00"),
        plan=SubscriptionPlan.STARTER,
        interval=BillingInterval.MONTHLY,
        status=status,
        source="direct",
        method="mpesa",
        external_reference=reference,
        received_on=today,
    )


async def test_the_same_reference_cannot_be_booked_twice(db, owner: Actor) -> None:
    subscription = await saved_card_org(db, owner)
    reference = f"QK{uuid.uuid4().hex[:8].upper()}"
    db.add(_direct(subscription, reference))
    await db.commit()

    db.add(_direct(subscription, reference))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


async def test_a_voided_reference_can_be_used_again(db, owner: Actor) -> None:
    subscription = await saved_card_org(db, owner)
    reference = f"QK{uuid.uuid4().hex[:8].upper()}"
    db.add(_direct(subscription, reference, status=SubscriptionInvoiceStatus.VOID))
    await db.commit()

    db.add(_direct(subscription, reference))
    await db.commit()


async def test_payments_without_a_reference_do_not_collide(db, owner: Actor) -> None:
    subscription = await saved_card_org(db, owner)
    db.add(_direct(subscription, None))
    db.add(_direct(subscription, None))
    await db.commit()


async def test_an_ordinary_invoice_is_a_paystack_one(db, owner: Actor) -> None:
    subscription = await saved_card_org(db, owner)
    invoice = SubscriptionInvoice(
        organization_id=subscription.organization_id,
        subscription_id=subscription.id,
        reference_code=f"SUB-{uuid.uuid4().hex[:8]}",
        period_start=today_nairobi(),
        period_end=today_nairobi() + timedelta(days=29),
        amount=Decimal("2000.00"),
    )
    db.add(invoice)
    await db.commit()
    await db.refresh(invoice)

    assert invoice.source == "paystack"
    assert invoice.method is None
    assert invoice.voided_at is None
    assert invoice.prior_access is None


def _sync_url(database: str) -> str:
    base, _, _ = settings.sync_database_url.rpartition("/")
    return f"{base}/{database}"


def test_the_migration_keeps_an_old_invoice_and_can_be_undone() -> None:
    name = f"rentflow_direct_{uuid.uuid4().hex[:8]}"
    admin = create_engine(_sync_url("postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')

    url = _sync_url(name)
    original = settings.DATABASE_URL_SYNC
    settings.DATABASE_URL_SYNC = url
    engine = create_engine(url)
    try:
        config = Config("alembic.ini")
        config.set_main_option("sqlalchemy.url", url)
        command.upgrade(config, BEFORE)

        org_id, subscription_id, invoice_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        today = today_nairobi()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO organizations (id, name, slug, operating_mode, subscription_plan,"
                    " is_active) VALUES (:id, 'Org', :slug, 'OWNER', 'STARTER', true)"
                ),
                {"id": org_id, "slug": f"dp-{uuid.uuid4().hex[:12]}"},
            )
            conn.execute(
                text(
                    "INSERT INTO subscriptions (id, organization_id, plan, interval, status, amount,"
                    " current_period_start, current_period_end, next_billing_date, failed_attempts)"
                    " VALUES (:id, :org, 'STARTER', 'MONTHLY', 'ACTIVE', 2000, :s, :e, :n, 0)"
                ),
                {"id": subscription_id, "org": org_id, "s": today, "e": today, "n": today},
            )
            conn.execute(
                text(
                    "INSERT INTO subscription_invoices (id, organization_id, reference_code,"
                    " subscription_id, period_start, period_end, amount, status, attempts) VALUES"
                    " (:id, :org, 'SUB-1', :sub, :s, :e, 2000, 'PAID', 0)"
                ),
                {"id": invoice_id, "org": org_id, "sub": subscription_id, "s": today, "e": today},
            )

        command.upgrade(config, "a2c4e6f8b0d1")
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT source, method, external_reference, voided_at, prior_access, status::text"
                    " FROM subscription_invoices WHERE id = :id"
                ),
                {"id": invoice_id},
            ).one()
            labels = [
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT e.enumlabel FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid"
                        " WHERE t.typname = 'subscription_invoice_status'"
                    )
                )
            ]
        assert tuple(row) == ("paystack", None, None, None, None, "PAID")
        assert "VOID" in labels

        command.downgrade(config, BEFORE)
        with engine.connect() as conn:
            columns = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_name = 'subscription_invoices'"
                    )
                )
            }
        assert "source" not in columns
        assert "prior_access" not in columns
    finally:
        engine.dispose()
        settings.DATABASE_URL_SYNC = original
        with admin.connect() as conn:
            conn.exec_driver_sql(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                f"WHERE datname = '{name}' AND pid <> pg_backend_pid()"
            )
            conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}"')
        admin.dispose()
