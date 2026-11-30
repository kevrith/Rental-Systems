"""Filling in the paid-until date for accounts that already exist.

The rule that matters: nobody who can write today loses that because of the
migration. Rows are written at the revision before it, in the shape the live
database holds, and read back after upgrading.
"""

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine, text

from alembic import command
from alembic.config import Config
from app.core.access import NAIROBI, today_nairobi
from app.core.config import settings

BEFORE = "b4d6f8a0c2e1"
T = today_nairobi()


def _noon(day):
    return datetime(day.year, day.month, day.day, 12, tzinfo=NAIROBI)


def _sync_url(database: str) -> str:
    base, _, _ = settings.sync_database_url.rpartition("/")
    return f"{base}/{database}"


def _org(conn, plan: str, *, trial_ends=None, lapsed=None) -> uuid.UUID:
    org_id = uuid.uuid4()
    conn.execute(
        text(
            "INSERT INTO organizations (id, name, slug, operating_mode, subscription_plan,"
            " is_active, trial_ends_at, subscription_lapsed_at) VALUES"
            " (:id, 'Org', :slug, 'OWNER', :plan, true, :trial, :lapsed)"
        ),
        {
            "id": org_id,
            "slug": f"acc-{uuid.uuid4().hex[:12]}",
            "plan": plan,
            "trial": _noon(trial_ends) if trial_ends else None,
            "lapsed": _noon(lapsed) if lapsed else None,
        },
    )
    return org_id


def _paid(conn, org_id, *, status: str, period_end, invoice: str = "PAID") -> None:
    subscription_id = uuid.uuid4()
    params = {
        "id": subscription_id,
        "org": org_id,
        "status": status,
        "start": period_end - timedelta(days=30),
        "end": period_end,
        "next": period_end + timedelta(days=1),
    }
    conn.execute(
        text(
            "INSERT INTO subscriptions (id, organization_id, plan, interval, status, amount,"
            " current_period_start, current_period_end, next_billing_date, failed_attempts)"
            " VALUES (:id, :org, 'STARTER', 'MONTHLY', :status, 2000, :start, :end, :next, 0)"
        ),
        params,
    )
    conn.execute(
        text(
            "INSERT INTO subscription_invoices (id, organization_id, reference_code,"
            " subscription_id, period_start, period_end, amount, status, attempts) VALUES"
            " (:invoice_id, :org, 'SUB-1', :id, :start, :end, 2000, :invoice, 0)"
        ),
        {**params, "invoice_id": uuid.uuid4(), "invoice": invoice},
    )


def _seed(engine) -> dict[str, uuid.UUID]:
    ids: dict[str, uuid.UUID] = {}
    with engine.begin() as conn:
        ids["staff"] = _org(conn, "ENTERPRISE")
        conn.execute(
            text(
                "INSERT INTO users (id, organization_id, full_name, email, phone_number,"
                " password_hash, role, is_active, is_email_verified, is_phone_verified,"
                " is_platform_staff) VALUES (:id, :org, 'Staff', :email, '+254700000001', 'x',"
                " 'OWNER', true, true, true, true)"
            ),
            {"id": uuid.uuid4(), "org": ids["staff"], "email": f"s-{uuid.uuid4().hex[:8]}@example.com"},
        )

        ids["trial"] = _org(conn, "TRIAL", trial_ends=T + timedelta(10))
        ids["trial_without_end"] = _org(conn, "TRIAL")

        ids["paying"] = _org(conn, "STARTER")
        _paid(conn, ids["paying"], status="ACTIVE", period_end=T + timedelta(20))
        ids["renewal_not_run"] = _org(conn, "STARTER")
        _paid(conn, ids["renewal_not_run"], status="ACTIVE", period_end=T - timedelta(3))
        ids["cancelled"] = _org(conn, "STARTER")
        _paid(conn, ids["cancelled"], status="CANCELLED", period_end=T + timedelta(5))
        ids["lapsed"] = _org(conn, "STARTER", lapsed=T - timedelta(30))
        _paid(conn, ids["lapsed"], status="LAPSED", period_end=T - timedelta(40))

        # Locked by the old checkout fault: opened the payment page, never paid.
        ids["wrongly_locked"] = _org(conn, "TRIAL", trial_ends=T + timedelta(8), lapsed=T - timedelta(2))
        _paid(conn, ids["wrongly_locked"], status="LAPSED", period_end=T + timedelta(25), invoice="FAILED")

        ids["moved_by_hand"] = _org(conn, "STARTER")
    return ids


@pytest.fixture(scope="module")
def migrated():
    name = f"rentflow_access_{uuid.uuid4().hex[:8]}"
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
        ids = _seed(engine)
        command.upgrade(config, "head")
        yield engine, ids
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


@pytest.mark.parametrize(
    ("account", "source", "until", "grace"),
    [
        ("staff", "GIFT", None, 0),
        ("trial", "TRIAL", T + timedelta(10), 0),
        ("trial_without_end", "TRIAL", None, 0),
        ("paying", "PAYMENT", T + timedelta(20), 7),
        ("renewal_not_run", "PAYMENT", T - timedelta(1), 7),
        ("cancelled", "PAYMENT", T + timedelta(5), 0),
        ("lapsed", "PAYMENT", T - timedelta(31), 0),
        ("wrongly_locked", "TRIAL", T + timedelta(8), 0),
        ("moved_by_hand", "GIFT", None, 0),
    ],
)
def test_an_existing_account_is_given_its_date(migrated, account, source, until, grace) -> None:
    engine, ids = migrated
    with engine.connect() as conn:
        row = conn.execute(
            text(
                "SELECT access_source::text, access_until, access_grace_days"
                " FROM organizations WHERE id = :id"
            ),
            {"id": ids[account]},
        ).one()

    assert tuple(row) == (source, until, grace)
