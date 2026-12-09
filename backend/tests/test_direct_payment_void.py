"""Taking back a payment recorded by mistake.

A void puts the account back exactly as it was before that payment, and only
the latest payment can be voided: the ones before it were built on what came
before them.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.core.access import AccessSource, today_nairobi
from app.models.audit import AuditLog
from app.models.organization import Organization, SubscriptionPlan
from app.models.subscription import (
    BillingInterval,
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.models.user import User
from app.services import access_service, subscription_service
from app.services.subscription_service import DirectPaymentInput
from tests.access_helpers import organisation, set_access
from tests.billing_helpers import saved_card_org
from tests.conftest import Actor, make_platform_staff

T = today_nairobi()


@pytest.fixture
async def staff(db, other_owner: Actor) -> User:
    await make_platform_staff(db, other_owner)
    return await db.get(User, uuid.UUID(other_owner.user["id"]))


def _input(**changes) -> DirectPaymentInput:
    values = {
        "plan": SubscriptionPlan.STARTER,
        "interval": BillingInterval.MONTHLY,
        "months": 1,
        "amount": Decimal("2000.00"),
        "method": "mpesa",
        "reference": f"QK{uuid.uuid4().hex[:8].upper()}",
        "received_on": T,
    }
    values.update(changes)
    return DirectPaymentInput(**values)


async def _record(db, organization: Organization, staff: User, **changes) -> SubscriptionInvoice:
    return await subscription_service.record_direct_payment(db, organization, staff, _input(**changes))


async def _void(
    db, organization: Organization, staff: User, invoice_id, reason: str = "Typed the wrong code"
):
    await subscription_service.void_direct_payment(db, organization, staff, invoice_id, reason)


async def _refused(db, organization: Organization, staff: User, invoice_id) -> HTTPException:
    with pytest.raises(HTTPException) as caught:
        await _void(db, organization, staff, invoice_id)
    await db.rollback()
    await db.refresh(organization)
    return caught.value


async def test_voiding_the_only_payment_on_a_trial_gives_the_trial_back(
    owner: Actor, staff: User, db
) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    trial_ends_at = datetime.now(UTC) + timedelta(days=10)
    organization.trial_ends_at = trial_ends_at
    await db.commit()
    prior_plan = organization.subscription_plan

    invoice = await _record(db, organization, staff)
    await _void(db, organization, staff, invoice.id, "Typed the wrong code")
    await db.refresh(organization)
    await db.refresh(invoice)

    assert organization.access_source == AccessSource.TRIAL
    assert organization.access_until == T + timedelta(10)
    assert organization.access_grace_days == 0
    assert organization.subscription_plan == prior_plan
    assert organization.trial_ends_at == trial_ends_at
    assert invoice.status == SubscriptionInvoiceStatus.VOID
    assert invoice.voided_at is not None
    assert invoice.void_reason == "Typed the wrong code"
    # The subscription the payment created no longer says the account is paying.
    subscription = await db.scalar(
        select(Subscription).where(Subscription.organization_id == organization.id)
    )
    assert subscription is not None
    assert subscription.status == SubscriptionStatus.CANCELLED
    assert await subscription_service.has_paid(db, subscription.id) is False


async def test_voiding_the_latest_of_two_restores_the_first(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    first = await _record(db, organization, staff)
    await db.refresh(organization)
    after_first = organization.access_until
    second = await _record(db, organization, staff, months=2, amount=Decimal("4000.00"))
    await db.refresh(organization)
    assert organization.access_until == second.period_end

    await _void(db, organization, staff, second.id)
    await db.refresh(organization)

    assert organization.access_until == after_first == first.period_end
    assert organization.access_source == AccessSource.PAYMENT
    assert organization.access_grace_days == 7
    subscription = await db.scalar(
        select(Subscription).where(Subscription.organization_id == organization.id)
    )
    assert subscription is not None
    assert subscription.status == SubscriptionStatus.ACTIVE
    assert subscription.current_period_end == first.period_end
    assert subscription.next_billing_date == first.period_end + timedelta(1)


async def test_the_older_of_two_cannot_be_voided_first(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    first = await _record(db, organization, staff)
    await _record(db, organization, staff)
    await db.refresh(organization)
    until = organization.access_until

    refusal = await _refused(db, organization, staff, first.id)

    assert refusal.status_code == 409
    assert refusal.detail == "Void the newer payment first"
    assert organization.access_until == until
    await db.refresh(first)
    assert first.status == SubscriptionInvoiceStatus.PAID


async def test_a_paystack_payment_cannot_be_voided(owner: Actor, staff: User, db) -> None:
    subscription = await saved_card_org(db, owner)
    organization = await organisation(db, owner)
    paystack_invoice = await db.scalar(
        select(SubscriptionInvoice).where(SubscriptionInvoice.subscription_id == subscription.id)
    )
    assert paystack_invoice is not None

    refusal = await _refused(db, organization, staff, paystack_invoice.id)

    assert refusal.status_code == 409
    assert refusal.detail == "Only a payment recorded by hand can be voided"


async def test_a_payment_made_by_card_afterwards_blocks_the_void(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    direct = await _record(db, organization, staff)
    subscription = await db.scalar(
        select(Subscription).where(Subscription.organization_id == organization.id)
    )
    assert subscription is not None
    db.add(
        SubscriptionInvoice(
            organization_id=organization.id,
            subscription_id=subscription.id,
            reference_code=f"SUB-{uuid.uuid4().hex[:8]}",
            period_start=direct.period_end + timedelta(1),
            period_end=direct.period_end + timedelta(30),
            amount=Decimal("2000.00"),
            status=SubscriptionInvoiceStatus.PAID,
            paid_at=datetime.now(UTC) + timedelta(seconds=5),
        )
    )
    await db.commit()

    refusal = await _refused(db, organization, staff, direct.id)

    assert refusal.detail == "Void the newer payment first"


async def test_days_paid_through_paystack_since_are_never_voided_away(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    direct = await _record(db, organization, staff)
    subscription = await db.scalar(
        select(Subscription).where(Subscription.organization_id == organization.id)
    )
    assert subscription is not None
    # A card payment that was paid earlier but only confirmed (and applied) now.
    paid = SubscriptionInvoice(
        organization_id=organization.id,
        subscription_id=subscription.id,
        reference_code=f"SUB-{uuid.uuid4().hex[:8]}",
        period_start=direct.period_end + timedelta(1),
        period_end=direct.period_end + timedelta(31),
        amount=Decimal("2000.00"),
        status=SubscriptionInvoiceStatus.PAID,
        paid_at=datetime.now(UTC) - timedelta(hours=2),  # before the direct payment was entered
    )
    db.add(paid)
    later_end = paid.period_end
    organization.access_until = later_end
    subscription.current_period_end = later_end
    await db.commit()

    refusal = await _refused(db, organization, staff, direct.id)

    assert refusal.status_code == 409
    assert organization.access_until == later_end


async def test_a_customer_who_cancelled_since_keeps_the_cancellation(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    invoice = await _record(db, organization, staff)
    subscription = await db.scalar(
        select(Subscription).where(Subscription.organization_id == organization.id)
    )
    assert subscription is not None
    await subscription_service.cancel(db, subscription, staff)
    await db.refresh(organization)

    refusal = await _refused(db, organization, staff, invoice.id)

    assert refusal.status_code == 409
    assert organization.access_grace_days == 0


async def test_a_payment_cannot_be_voided_twice(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    invoice = await _record(db, organization, staff)
    await _void(db, organization, staff, invoice.id)

    refusal = await _refused(db, organization, staff, invoice.id)

    assert refusal.status_code == 409


async def test_another_accounts_payment_is_not_found(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)

    refusal = await _refused(db, organization, staff, uuid.uuid4())

    assert refusal.status_code == 404


async def test_a_gift_given_since_blocks_the_void(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    invoice = await _record(db, organization, staff)
    await access_service.give_gift(db, organization, staff, duration="forever", reason="First adopter")
    await db.refresh(organization)

    refusal = await _refused(db, organization, staff, invoice.id)

    assert refusal.status_code == 409
    assert organization.access_source == AccessSource.GIFT


async def test_a_voided_reference_can_be_recorded_again(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    reference = f"QK{uuid.uuid4().hex[:8].upper()}"
    wrong = await _record(db, organization, staff, reference=reference, amount=Decimal("200.00"))
    await _void(db, organization, staff, wrong.id)

    right = await _record(db, organization, staff, reference=reference)

    assert right.status == SubscriptionInvoiceStatus.PAID
    assert right.external_reference == reference


async def test_a_voided_payment_counts_for_nothing_afterwards(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    invoice = await _record(db, organization, staff, months=12, amount=Decimal("24000.00"))
    await _void(db, organization, staff, invoice.id)
    await db.refresh(organization)

    # Ending a gift brings back paid days; days that were voided are not paid days.
    await access_service.give_gift(db, organization, staff, duration="forever", reason="Friend")
    await access_service.end_gift(db, organization, staff, reason="Over")
    await db.refresh(organization)

    assert organization.access_source == AccessSource.GIFT
    assert organization.access_until is not None
    assert organization.access_until < T


async def test_the_void_is_in_the_customers_log(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    invoice = await _record(db, organization, staff, amount=Decimal("1500.00"))

    await _void(db, organization, staff, invoice.id, "Customer paid the wrong amount")

    audit = await db.scalar(
        select(AuditLog).where(
            AuditLog.organization_id == organization.id, AuditLog.action == "subscription.payment_voided"
        )
    )
    assert audit is not None
    assert audit.entity_id == invoice.id
    assert "1500.00" in audit.summary
    assert "Customer paid the wrong amount" in audit.summary
    assert audit.actor_name == staff.full_name
