"""Who writes the paid-until date: sign-up, payment and cancelling."""

import uuid
from datetime import date, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import AccessSource, nairobi_date, today_nairobi
from app.models.organization import Organization, SubscriptionPlan
from app.models.subscription import (
    BillingInterval,
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.services import subscription_service
from tests.access_helpers import organisation, set_access
from tests.conftest import Actor, make_platform_staff, unique_phone, unique_suffix
from tests.test_google_auth import _identity, _register_payload, _stub

ONE_DAY = timedelta(days=1)


async def _invoice(
    db: AsyncSession, owner: Actor, *, checkout: bool, start: date | None = None
) -> SubscriptionInvoice:
    """A pending monthly Starter invoice: a checkout, or a renewal."""
    organization_id = uuid.UUID(owner.user["organization_id"])
    start = start or today_nairobi()
    end = subscription_service._period_end(start, BillingInterval.MONTHLY)
    subscription = Subscription(
        organization_id=organization_id,
        plan=SubscriptionPlan.STARTER,
        interval=BillingInterval.MONTHLY,
        status=SubscriptionStatus.PAST_DUE,
        amount=Decimal("2000.00"),
        current_period_start=start,
        current_period_end=end,
        next_billing_date=start,
    )
    db.add(subscription)
    await db.flush()
    invoice = SubscriptionInvoice(
        organization_id=organization_id,
        subscription_id=subscription.id,
        reference_code=f"SUB-{unique_suffix()[:8]}",
        period_start=start,
        period_end=end,
        amount=Decimal("2000.00"),
        plan=SubscriptionPlan.STARTER if checkout else None,
        interval=BillingInterval.MONTHLY if checkout else None,
        status=SubscriptionInvoiceStatus.PENDING,
    )
    invoice.subscription = subscription
    db.add(invoice)
    await db.commit()
    return invoice


async def _pay(db: AsyncSession, invoice: SubscriptionInvoice) -> None:
    await subscription_service.mark_paid(db, invoice, paid_at=None)
    await db.commit()


# ----------------------------------------------------------------- sign-up


def _assert_on_trial(organization: Organization) -> None:
    assert organization.access_source == AccessSource.TRIAL
    assert organization.access_until == nairobi_date(organization.trial_ends_at)
    assert organization.access_grace_days == 0


async def test_a_new_account_is_on_trial_until_a_date(owner: Actor, db) -> None:
    _assert_on_trial(await organisation(db, owner))


async def test_a_google_sign_up_is_on_trial_until_a_date(client: AsyncClient, db, monkeypatch) -> None:
    _stub(monkeypatch, _identity())

    response = await client.post("/api/v1/auth/google/register", json=_register_payload())

    assert response.status_code == 201, response.text
    organization = await db.get(Organization, uuid.UUID(response.json()["organization"]["id"]))
    _assert_on_trial(organization)


async def test_an_account_created_by_staff_is_on_trial_whatever_its_plan(owner: Actor, db) -> None:
    await make_platform_staff(db, owner)
    suffix = unique_suffix()

    response = await owner.post(
        "/api/v1/internal/organizations",
        json={
            "name": f"Concierge {suffix}",
            "owner_full_name": "Mary Atieno",
            "owner_email": f"mary-{suffix}@example.com",
            "owner_phone": unique_phone(),
            "plan": "starter",
        },
    )

    assert response.status_code == 201, response.text
    organization = await db.scalar(
        select(Organization).where(Organization.id == uuid.UUID(response.json()["id"]))
    )
    _assert_on_trial(organization)


# ----------------------------------------------------------------- payment


async def test_paying_during_a_trial_starts_the_month_when_the_trial_ends(owner: Actor, db) -> None:
    today = today_nairobi()
    await set_access(db, owner, AccessSource.TRIAL, today + timedelta(10))
    invoice = await _invoice(db, owner, checkout=True)

    await _pay(db, invoice)

    organization = await organisation(db, owner)
    assert invoice.period_start == today + timedelta(11)
    assert organization.access_source == AccessSource.PAYMENT
    assert organization.access_until == invoice.period_end
    assert organization.access_grace_days == 7
    assert invoice.subscription.next_billing_date == invoice.period_end + ONE_DAY


async def test_paying_after_the_date_has_passed_starts_today(owner: Actor, db) -> None:
    today = today_nairobi()
    await set_access(db, owner, AccessSource.PAYMENT, today - timedelta(40), 7)
    invoice = await _invoice(db, owner, checkout=True)

    await _pay(db, invoice)

    assert invoice.period_start == today
    assert (await organisation(db, owner)).access_until == invoice.period_end


async def test_a_renewal_moves_the_date_to_the_end_of_its_period(owner: Actor, db) -> None:
    today = today_nairobi()
    await set_access(db, owner, AccessSource.PAYMENT, today - ONE_DAY, 7)
    invoice = await _invoice(db, owner, checkout=False, start=today)

    await _pay(db, invoice)

    assert invoice.period_start == today
    assert (await organisation(db, owner)).access_until == invoice.period_end


async def test_a_late_confirmation_leaves_a_forever_gift_alone(owner: Actor, db) -> None:
    await set_access(db, owner, AccessSource.GIFT, None, 14)
    invoice = await _invoice(db, owner, checkout=True)

    await _pay(db, invoice)

    organization = await organisation(db, owner)
    assert (organization.access_source, organization.access_until) == (AccessSource.GIFT, None)


async def test_a_payment_after_a_year_gift_starts_when_the_gift_ends(owner: Actor, db) -> None:
    today = today_nairobi()
    await set_access(db, owner, AccessSource.GIFT, today + timedelta(200), 14)
    invoice = await _invoice(db, owner, checkout=True)

    await _pay(db, invoice)

    assert invoice.period_start == today + timedelta(201)
    assert (await organisation(db, owner)).access_until == invoice.period_end


# ----------------------------------------------------------------- cancelling


async def test_cancelling_removes_the_grace(owner: Actor, db) -> None:
    invoice = await _invoice(db, owner, checkout=True)
    await set_access(db, owner, AccessSource.TRIAL, today_nairobi() - ONE_DAY)
    await _pay(db, invoice)
    paid_until = (await organisation(db, owner)).access_until
    assert paid_until == invoice.period_end

    response = await owner.post("/api/v1/billing/subscription/cancel")

    assert response.status_code == 200, response.text
    organization = await organisation(db, owner)
    assert (organization.access_until, organization.access_grace_days) == (paid_until, 0)
