"""Gifts and money that is already there, or arrives late.

A gift must never cost someone days they paid for, and must never restart
charging their card.
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from celery.schedules import crontab
from sqlalchemy import select

from app.core.access import (
    AccessSource,
    AccessState,
    grace_ends_on,
    today_nairobi,
)
from app.models.audit import AuditLog
from app.models.organization import SubscriptionPlan
from app.models.subscription import (
    BillingInterval,
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.services import paystack_service, subscription_service
from app.tasks import scheduled
from app.tasks.celery_app import celery_app
from tests.access_helpers import organisation, set_access
from tests.conftest import Actor, make_platform_staff
from tests.test_subscription_billing import _subscribed_org


@pytest.fixture
async def staff(db, other_owner: Actor) -> Actor:
    await make_platform_staff(db, other_owner)
    return other_owner


async def _give(staff: Actor, owner: Actor, duration: str):
    url = f"/api/v1/internal/organizations/{owner.user['organization_id']}/gift"
    response = await staff.post(url, json={"duration": duration, "reason": "First adopter"})
    assert response.status_code == 200, response.text


async def _end(staff: Actor, owner: Actor):
    url = f"/api/v1/internal/organizations/{owner.user['organization_id']}/gift/end"
    return await staff.post(url, json={"reason": "Asked to stop"})


async def _paid_up_to(db, owner: Actor, last_day: date) -> Subscription:
    """A card subscription whose paid period ends on `last_day`."""
    subscription = await _subscribed_org(db, owner)
    invoice = await db.scalar(
        select(SubscriptionInvoice).where(SubscriptionInvoice.subscription_id == subscription.id)
    )
    invoice.period_end = last_day
    subscription.current_period_end = last_day
    subscription.next_billing_date = last_day + timedelta(days=1)
    await set_access(db, owner, AccessSource.PAYMENT, last_day, 7)
    return subscription


async def _unconfirmed(db, subscription: Subscription, *, checkout: bool) -> SubscriptionInvoice:
    """A charge Paystack has not yet confirmed to us."""
    start = subscription.next_billing_date
    invoice = SubscriptionInvoice(
        organization_id=subscription.organization_id,
        subscription_id=subscription.id,
        reference_code=f"SUB-{uuid.uuid4().hex[:8]}",
        period_start=start,
        period_end=subscription_service._period_end(start, BillingInterval.MONTHLY),
        amount=Decimal("2000.00"),
        plan=SubscriptionPlan.STARTER if checkout else None,
        interval=BillingInterval.MONTHLY if checkout else None,
        status=SubscriptionInvoiceStatus.FAILED,
    )
    db.add(invoice)
    await db.commit()
    return invoice


async def _confirm(db, subscription: Subscription, invoice: SubscriptionInvoice) -> None:
    await db.refresh(subscription)
    invoice.subscription = subscription
    await subscription_service.mark_paid(db, invoice, paid_at=None)
    await db.commit()


# ----------------------------------------------------------------- ending a gift


async def test_ending_a_gift_gives_back_the_paid_days(staff: Actor, owner: Actor, db) -> None:
    paid_until = today_nairobi() + timedelta(300)
    await _paid_up_to(db, owner, paid_until)
    await _give(staff, owner, "year")

    response = await _end(staff, owner)

    assert response.status_code == 200, response.text
    assert response.json()["access_state"] == "paid"
    organization = await organisation(db, owner)
    assert (organization.access_source, organization.access_until) == (AccessSource.PAYMENT, paid_until)
    assert organization.access_grace_days == 7


async def test_ending_a_gift_never_leaves_less_than_fourteen_days(staff: Actor, owner: Actor, db) -> None:
    await _paid_up_to(db, owner, today_nairobi() + timedelta(2))
    await _give(staff, owner, "forever")

    await _end(staff, owner)

    organization = await organisation(db, owner)
    assert organization.access_state == AccessState.GRACE
    assert grace_ends_on(organization.access_until, organization.access_grace_days) == (
        today_nairobi() + timedelta(13)
    )


async def test_the_staff_organisation_gift_cannot_be_ended(staff: Actor, db) -> None:
    await set_access(db, staff, AccessSource.GIFT, None)

    response = await _end(staff, staff)

    assert response.status_code == 409
    assert response.json()["detail"] == "The staff organisation does not need a gift"


async def test_the_list_marks_the_staff_organisation(staff: Actor, owner: Actor) -> None:
    rows = (await staff.get("/api/v1/internal/organizations/detail")).json()
    marked = {row["id"]: row["is_staff_organization"] for row in rows}

    assert marked[staff.user["organization_id"]] is True
    assert marked[owner.user["organization_id"]] is False


# ----------------------------------------------------------------- money arriving late


async def test_a_late_renewal_during_a_year_gift_adds_days_and_charges_nothing_more(
    staff: Actor, owner: Actor, db
) -> None:
    subscription = await _paid_up_to(db, owner, today_nairobi() - timedelta(1))
    invoice = await _unconfirmed(db, subscription, checkout=False)
    await _give(staff, owner, "year")
    gift_until = (await organisation(db, owner)).access_until

    await _confirm(db, subscription, invoice)

    assert invoice.status == SubscriptionInvoiceStatus.PAID
    assert invoice.period_start == gift_until + timedelta(1)
    assert subscription.status == SubscriptionStatus.CANCELLED
    assert subscription.cancelled_at is not None
    organization = await organisation(db, owner)
    assert (organization.access_source, organization.access_until) == (AccessSource.GIFT, invoice.period_end)


@pytest.mark.parametrize("checkout", [False, True])
async def test_money_arriving_during_a_forever_gift_is_flagged_not_applied(
    staff: Actor, owner: Actor, db, checkout
) -> None:
    subscription = await _paid_up_to(db, owner, today_nairobi() - timedelta(1))
    invoice = await _unconfirmed(db, subscription, checkout=checkout)
    await _give(staff, owner, "forever")

    await _confirm(db, subscription, invoice)

    assert invoice.status == SubscriptionInvoiceStatus.PAID
    assert subscription.status == SubscriptionStatus.CANCELLED
    organization = await organisation(db, owner)
    assert (organization.access_source, organization.access_until) == (AccessSource.GIFT, None)
    summaries = await db.scalars(
        select(AuditLog.summary).where(
            AuditLog.action == "subscription.paid_during_gift",
            AuditLog.organization_id == organization.id,
        )
    )
    assert "refund" in summaries.one()


# ----------------------------------------------------------------- the billing day


def test_the_biller_runs_just_after_midnight() -> None:
    """Later, and every card payer is shown as overdue until it has run."""
    entry = celery_app.conf.beat_schedule["charge-due-subscriptions"]
    assert entry["schedule"] == crontab(hour=0, minute=5)


async def test_the_biller_works_by_the_nairobi_date(owner: Actor, db, monkeypatch) -> None:
    tomorrow = today_nairobi() + timedelta(1)
    subscription = await _paid_up_to(db, owner, tomorrow - timedelta(1))
    charged: list[str] = []

    async def offline(**kwargs):
        charged.append(kwargs["email"])
        raise paystack_service.PaystackError("Declined")

    monkeypatch.setattr(paystack_service, "charge_authorization", offline)
    monkeypatch.setattr(scheduled, "today_nairobi", lambda: tomorrow)
    captured: list = []
    monkeypatch.setattr(
        scheduled,
        "run_async",
        lambda work: captured.append(work) or {"charged": 0, "failed": 0, "no_card": 0},
    )
    scheduled.charge_due_subscriptions.run.__wrapped__()
    await captured[0](db)

    await db.refresh(subscription)
    assert subscription.failed_attempts == 1


async def test_a_failed_charge_counts_its_grace_from_the_nairobi_date(owner: Actor, db, monkeypatch) -> None:
    subscription = await _subscribed_org(db, owner)
    monkeypatch.setattr(subscription_service, "today_nairobi", lambda: date(2031, 5, 5))

    await subscription_service.mark_failed_without_invoice(db, subscription, "No saved card")

    assert subscription.grace_ends_at == date(2031, 5, 12)
