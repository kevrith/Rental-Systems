"""Renewals must not charge more than was said, undo a cancellation, or stop
because one account went wrong."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest

from app.core.access import AccessSource, today_nairobi
from app.models.subscription import SubscriptionStatus
from app.services import paystack_service, subscription_service
from app.tasks import scheduled
from tests.access_helpers import organisation, set_access
from tests.billing_helpers import saved_card_org
from tests.conftest import Actor
from tests.test_quotes import _property_with_units
from tests.test_renewals import FakePaystack, _renew, _renewal_invoices


@pytest.fixture
def paystack(monkeypatch) -> FakePaystack:
    fake = FakePaystack()
    monkeypatch.setattr(paystack_service, "charge_authorization", fake.charge)
    monkeypatch.setattr(paystack_service, "verify_transaction", fake.verify)
    return fake


async def _told(db, subscription, amount: str) -> None:
    subscription.renewal_noticed_for = subscription.next_billing_date
    subscription.renewal_noticed_amount = Decimal(amount)
    await db.commit()


async def test_units_added_after_the_notice_are_not_charged_this_time(
    owner: Actor, db, paystack: FakePaystack
) -> None:
    subscription = await saved_card_org(db, owner)
    await _property_with_units(owner, 10)
    await _told(db, subscription, "2000.00")
    await _property_with_units(owner, 5)

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("2000.00")]


async def test_units_removed_after_the_notice_lower_the_charge(
    owner: Actor, db, paystack: FakePaystack
) -> None:
    subscription = await saved_card_org(db, owner)
    units = await _property_with_units(owner, 13)
    await _told(db, subscription, "2450.00")
    assert (await owner.delete(f"/api/v1/units/{units[0]['id']}")).status_code in (200, 204)

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("2300.00")]


async def _pending_renewal(db, owner: Actor, paystack: FakePaystack):
    subscription = await saved_card_org(db, owner)
    paystack.charge_answer = "pending"
    assert await _renew(db, subscription) == "waiting"
    [invoice] = await _renewal_invoices(db, subscription)
    return subscription, invoice


async def test_a_late_confirmation_does_not_undo_a_cancellation(
    owner: Actor, db, paystack: FakePaystack
) -> None:
    subscription, invoice = await _pending_renewal(db, owner, paystack)
    assert (await owner.post("/api/v1/billing/subscription/cancel")).status_code == 200

    await subscription_service.confirm_charge(db, invoice.paystack_reference)

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatus.CANCELLED
    assert subscription.cancelled_at is not None
    organization = await organisation(db, owner)
    # The money bought the period; cancelling still means no grace after it.
    assert (organization.access_until, organization.access_grace_days) == (invoice.period_end, 0)


async def test_a_late_confirmation_never_moves_the_date_back_or_loses_days(
    owner: Actor, db, paystack: FakePaystack
) -> None:
    subscription, invoice = await _pending_renewal(db, owner, paystack)
    # Meanwhile the same month was paid some other way.
    already = today_nairobi() + timedelta(40)
    await set_access(db, owner, AccessSource.PAYMENT, already, 7)
    subscription.next_billing_date = already + timedelta(1)
    subscription.current_period_end = already
    await db.commit()

    await subscription_service.confirm_charge(db, invoice.paystack_reference)

    await db.refresh(subscription)
    await db.refresh(invoice)
    assert invoice.period_start == already + timedelta(1)
    assert subscription.next_billing_date == invoice.period_end + timedelta(1)
    assert (await organisation(db, owner)).access_until == invoice.period_end


async def test_one_failing_renewal_does_not_stop_the_rest(
    owner: Actor, other_owner: Actor, db, monkeypatch
) -> None:
    mine = []
    for who in (owner, other_owner):
        subscription = await saved_card_org(db, who)
        subscription.billing_email = f"{uuid.uuid4().hex}@example.com"
        mine.append(subscription)
    await db.commit()
    # Read now: the task's rollback expires rows held by this session.
    emails = {subscription.id: subscription.billing_email for subscription in mine}
    tried: list[str] = []
    prepared: list[uuid.UUID] = []
    real_amount = subscription_service._renewal_amount

    async def first_one_breaks(db_, subscription, period_start):
        # Fails inside the open transaction, so the loop has to roll back.
        prepared.append(subscription.id)
        if len(prepared) == 1:
            raise RuntimeError("something unexpected")
        return await real_amount(db_, subscription, period_start)

    async def charge(**kwargs):
        tried.append(kwargs["email"])
        raise paystack_service.PaystackError("Declined")

    async def declined(reference: str):
        raise paystack_service.PaystackUnknownReference("not found")

    monkeypatch.setattr(subscription_service, "_renewal_amount", first_one_breaks)
    monkeypatch.setattr(paystack_service, "charge_authorization", charge)
    monkeypatch.setattr(paystack_service, "verify_transaction", declined)
    captured: list = []
    monkeypatch.setattr(
        scheduled,
        "run_async",
        lambda work: captured.append(work) or {"charged": 0, "failed": 0, "no_card": 0},
    )
    scheduled.charge_due_subscriptions.run.__wrapped__()
    await captured[0](db)

    # Everyone after the broken one was still attempted.
    broken = prepared[0]
    for subscription_id, email in emails.items():
        if subscription_id != broken:
            assert email in tried
