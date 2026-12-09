"""Money a customer paid RentFlow directly, recorded by staff.

What matters: the date shown before saving is the date saved, days already held
are never thrown away, the same M-PESA code is never booked twice, and a
customer who pays this way is never charged by the biller afterwards.
"""

import asyncio
import calendar
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.access import NAIROBI, AccessSource, grace_ends_on, today_nairobi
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
from app.services import subscription_service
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


def _months_later(start: date, months: int) -> date:
    index = start.year * 12 + start.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


async def _subscription(db, organization: Organization) -> Subscription | None:
    return await db.scalar(select(Subscription).where(Subscription.organization_id == organization.id))


async def _invoices(db, organization: Organization) -> list[SubscriptionInvoice]:
    return list(
        await db.scalars(
            select(SubscriptionInvoice).where(SubscriptionInvoice.organization_id == organization.id)
        )
    )


async def _refused(db, organization: Organization, staff: User, data: DirectPaymentInput) -> HTTPException:
    with pytest.raises(HTTPException) as caught:
        await subscription_service.record_direct_payment(db, organization, staff, data)
    await db.rollback()
    await db.refresh(organization)
    return caught.value


async def test_preview_and_record_agree(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    data = _input(months=3, amount=Decimal("6000.00"))

    preview = await subscription_service.preview_direct_payment(db, organization, data)
    assert await _invoices(db, organization) == []  # a preview writes nothing

    invoice = await subscription_service.record_direct_payment(db, organization, staff, data)
    await db.refresh(organization)

    assert preview.period_start == invoice.period_start == T + timedelta(11)
    assert preview.period_end == invoice.period_end
    assert invoice.period_end == _months_later(T + timedelta(11), 3) - timedelta(1)
    assert preview.access_until == organization.access_until == invoice.period_end
    assert preview.grace_ends_on == grace_ends_on(organization.access_until, 7)


async def test_a_payment_on_a_trial_starts_after_it(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    organization.trial_ends_at = None

    invoice = await subscription_service.record_direct_payment(db, organization, staff, _input())
    await db.refresh(organization)

    assert invoice.period_start == T + timedelta(11)
    assert organization.access_source == AccessSource.PAYMENT
    assert organization.access_grace_days == 7
    assert organization.subscription_plan == SubscriptionPlan.STARTER
    assert organization.trial_ends_at is None


async def test_an_account_with_days_left_is_extended(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.PAYMENT, T + timedelta(20), 7)

    invoice = await subscription_service.record_direct_payment(db, organization, staff, _input())
    await db.refresh(organization)

    assert invoice.period_start == T + timedelta(21)
    assert organization.access_until == invoice.period_end


async def test_a_lapsed_account_starts_today(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.PAYMENT, T - timedelta(40), 7)

    invoice = await subscription_service.record_direct_payment(db, organization, staff, _input())

    assert invoice.period_start == T


async def test_annual_and_enterprise(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.PAYMENT, T + timedelta(20), 7)
    annual = _input(
        interval=BillingInterval.ANNUAL,
        months=7,  # months mean nothing for a year
        amount=Decimal("20000.00"),
    )

    invoice = await subscription_service.record_direct_payment(db, organization, staff, annual)

    start = T + timedelta(21)
    assert invoice.period_start == start
    assert invoice.period_end == _months_later(start, 12) - timedelta(1)
    subscription = await _subscription(db, organization)
    assert subscription is not None
    assert subscription.interval == BillingInterval.ANNUAL
    assert subscription.amount == Decimal("20000.00")

    enterprise = _input(plan=SubscriptionPlan.ENTERPRISE, amount=Decimal("123456.00"), method="bank")
    await subscription_service.record_direct_payment(db, organization, staff, enterprise)
    await db.refresh(organization)
    await db.refresh(subscription)
    assert organization.subscription_plan == SubscriptionPlan.ENTERPRISE
    assert subscription.amount == Decimal("123456.00")  # one month, as received


async def test_an_enterprise_payment_for_several_months_is_kept_as_the_monthly_price(
    owner: Actor, staff: User, db
) -> None:
    organization = await organisation(db, owner)
    data = _input(plan=SubscriptionPlan.ENTERPRISE, months=3, amount=Decimal("30000.00"), method="bank")

    await subscription_service.record_direct_payment(db, organization, staff, data)

    subscription = await _subscription(db, organization)
    assert subscription is not None
    assert subscription.amount == Decimal("10000.00")


async def test_the_saved_card_is_forgotten_and_never_charged(owner: Actor, staff: User, db) -> None:
    subscription = await saved_card_org(db, owner)
    organization = await organisation(db, owner)
    subscription.status = SubscriptionStatus.PAST_DUE
    subscription.failed_attempts = 2
    subscription.grace_ends_at = T + timedelta(3)
    await db.commit()

    await subscription_service.record_direct_payment(db, organization, staff, _input())
    await db.refresh(subscription)

    assert subscription.paystack_authorization_code is None
    assert subscription.card_last4 is None
    assert subscription.card_brand is None
    assert subscription.status == SubscriptionStatus.ACTIVE
    assert subscription.failed_attempts == 0
    assert subscription.grace_ends_at is None
    assert subscription.auto_renews is False
    due = await subscription_service.due_for_renewal(db, T + timedelta(90))
    assert subscription.id not in {row.id for row in due}


async def test_a_cancelled_account_is_active_again(owner: Actor, staff: User, db) -> None:
    subscription = await saved_card_org(db, owner)
    organization = await organisation(db, owner)
    subscription.status = SubscriptionStatus.CANCELLED
    await db.commit()

    await subscription_service.record_direct_payment(db, organization, staff, _input())
    await db.refresh(subscription)

    assert subscription.status == SubscriptionStatus.ACTIVE
    assert subscription.cancelled_at is None


async def test_the_same_reference_twice(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    reference = f"QK{uuid.uuid4().hex[:8].upper()}"
    await subscription_service.record_direct_payment(db, organization, staff, _input(reference=reference))
    until = (await organisation(db, owner)).access_until

    again = await _refused(db, organization, staff, _input(reference=reference.lower()))

    assert again.status_code == 409
    assert again.detail == "That reference has already been recorded"
    assert (await organisation(db, owner)).access_until == until
    assert len(await _invoices(db, organization)) == 1


async def test_two_staff_entering_the_same_code_at_once(owner: Actor, staff: User, db, db_engine) -> None:
    organization = await organisation(db, owner)
    reference = f"QK{uuid.uuid4().hex[:8].upper()}"
    factory = async_sessionmaker(bind=db_engine, expire_on_commit=False, autoflush=False)

    async def attempt() -> str:
        async with factory() as session:
            same_org = await session.get(Organization, organization.id)
            same_staff = await session.get(User, staff.id)
            try:
                await subscription_service.record_direct_payment(
                    session, same_org, same_staff, _input(reference=reference)
                )
            except HTTPException as exc:
                return str(exc.status_code)
            return "recorded"

    results = await asyncio.gather(attempt(), attempt())

    assert sorted(results) == ["409", "recorded"]
    assert len(await _invoices(db, organization)) == 1


async def test_two_different_payments_at_once_both_count(owner: Actor, staff: User, db, db_engine) -> None:
    organization = await set_access(db, owner, AccessSource.PAYMENT, T + timedelta(5), 7)
    factory = async_sessionmaker(bind=db_engine, expire_on_commit=False, autoflush=False)

    async def attempt() -> None:
        async with factory() as session:
            same_org = await session.get(Organization, organization.id)
            same_staff = await session.get(User, staff.id)
            await subscription_service.record_direct_payment(session, same_org, same_staff, _input())

    await asyncio.gather(attempt(), attempt())

    invoices = await _invoices(db, organization)
    starts = sorted(invoice.period_start for invoice in invoices)
    assert starts[0] == T + timedelta(6)
    assert starts[1] == invoices_end(invoices, starts[0]) + timedelta(
        1
    )  # the second starts where the first ends


def invoices_end(invoices: list[SubscriptionInvoice], start: date) -> date:
    return next(invoice.period_end for invoice in invoices if invoice.period_start == start)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"amount": Decimal("0")}, "The amount must be more than zero"),
        ({"amount": Decimal("-5")}, "The amount must be more than zero"),
        ({"received_on": T + timedelta(1)}, "The payment cannot be dated in the future"),
        ({"reference": None}, "Enter the M-PESA code or bank reference"),
        ({"reference": "  "}, "Enter the M-PESA code or bank reference"),
        ({"reference": "ab"}, "The reference must be 3 to 64 characters"),
        ({"months": 0}, "Months must be between 1 and 12"),
        ({"months": 13}, "Months must be between 1 and 12"),
        ({"plan": SubscriptionPlan.TRIAL}, "Choose a paid plan"),
    ],
)
async def test_a_payment_that_makes_no_sense_changes_nothing(
    change, message, owner: Actor, staff: User, db
) -> None:
    organization = await organisation(db, owner)
    before = (organization.access_source, organization.access_until)

    refusal = await _refused(db, organization, staff, _input(**change))

    assert refusal.status_code == 422
    assert refusal.detail == message
    await db.refresh(organization)
    assert (organization.access_source, organization.access_until) == before
    assert await _invoices(db, organization) == []


async def test_cash_needs_no_reference(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)

    invoice = await subscription_service.record_direct_payment(
        db, organization, staff, _input(method="cash", reference=None)
    )

    assert invoice.method == "cash"
    assert invoice.external_reference is None


async def test_the_staff_organisation_is_refused(staff: User, db) -> None:
    organization = await db.get(Organization, staff.organization_id)

    refusal = await _refused(db, organization, staff, _input())

    assert refusal.status_code == 409
    assert await _invoices(db, organization) == []


async def test_a_running_gift_is_refused(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.GIFT, None, 14)

    refusal = await _refused(db, organization, staff, _input())

    assert refusal.status_code == 409
    assert (
        refusal.detail == "The account is free of charge right now. End the gift before recording a payment."
    )
    assert await _invoices(db, organization) == []
    with pytest.raises(HTTPException) as caught:
        await subscription_service.preview_direct_payment(db, organization, _input())
    assert caught.value.status_code == 409


async def test_an_ended_gift_can_be_paid_for(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.GIFT, T - timedelta(3), 14)

    invoice = await subscription_service.record_direct_payment(db, organization, staff, _input())
    await db.refresh(organization)

    assert invoice.period_start == T
    assert organization.access_source == AccessSource.PAYMENT


async def test_an_account_with_no_subscription_gets_one(owner: Actor, staff: User, db) -> None:
    organization = await organisation(db, owner)
    assert await _subscription(db, organization) is None

    invoice = await subscription_service.record_direct_payment(db, organization, staff, _input())

    subscription = await _subscription(db, organization)
    assert subscription is not None
    assert subscription.status == SubscriptionStatus.ACTIVE
    assert subscription.plan == SubscriptionPlan.STARTER
    assert subscription.amount == Decimal("2000.00")
    assert subscription.current_period_start == invoice.period_start
    assert subscription.current_period_end == invoice.period_end
    assert subscription.next_billing_date == invoice.period_end + timedelta(1)
    assert subscription.has_saved_card is False


async def test_what_is_kept_about_the_payment(owner: Actor, staff: User, db) -> None:
    organization = await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10), 0)
    received = T - timedelta(2)

    invoice = await subscription_service.record_direct_payment(
        db,
        organization,
        staff,
        _input(reference=" qk12ab34 ", received_on=received, amount=Decimal("1900.50")),
    )

    assert invoice.source == "direct"
    assert invoice.method == "mpesa"
    assert invoice.external_reference == "QK12AB34"
    assert invoice.status == SubscriptionInvoiceStatus.PAID
    assert invoice.amount == Decimal("1900.50")
    assert invoice.received_on == received
    assert invoice.recorded_by_id == staff.id
    assert invoice.paid_at is not None
    assert invoice.paid_at.astimezone(NAIROBI).date() == received
    assert invoice.prior_access is not None
    assert invoice.prior_access["source"] == "TRIAL"
    assert invoice.prior_access["until"] == str(T + timedelta(10))
    assert invoice.prior_access["grace_days"] == 0

    audit = await db.scalar(
        select(AuditLog).where(
            AuditLog.organization_id == organization.id, AuditLog.action == "subscription.payment_recorded"
        )
    )
    assert audit is not None
    assert audit.entity_id == invoice.id
    assert "1900.50" in audit.summary
    assert "QK12AB34" in audit.summary
    assert audit.actor_name == staff.full_name
