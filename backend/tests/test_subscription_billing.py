"""RentFlow's own subscription billing (Sprint 27, US-113).

The money here flows the other way from the rest of the suite: an organisation
paying RentFlow, not a tenant paying a landlord. What is worth pinning down is
that the two never cross, that a saved card is what makes a renewal possible,
and that failing to pay costs an account its *write* access and nothing else.
"""

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.access import AccessSource, today_nairobi
from app.core.config import settings
from app.core.plans import PLAN_PRICES, price_for
from app.models.organization import Organization, SubscriptionPlan
from app.models.subscription import (
    BillingInterval,
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.services import paystack_service, subscription_service
from app.tasks import scheduled
from tests.conftest import Actor
from tests.test_paystack import SECRET_KEY, _sign


def _charge_body(reference: str, amount_kes: int, *, reusable: bool = True) -> dict:
    return {
        "event": "charge.success",
        "data": {
            "reference": reference,
            "status": "success",
            "amount": amount_kes * 100,
            "currency": "KES",
            "channel": "card",
            "paid_at": "2026-09-09T09:30:00.000Z",
            "gateway_response": "Successful",
            "authorization": {
                "authorization_code": "AUTH_testcode123",
                "last4": "4081",
                "brand": "visa",
                "reusable": reusable,
            },
        },
    }


def _ok_charge(amount: Decimal) -> paystack_service.ChargeResult:
    return paystack_service.ChargeResult(reference="x", success=True, status="success", amount=amount)


async def _subscribed_org(db, owner: Actor, *, plan=SubscriptionPlan.STARTER) -> Subscription:
    """An organisation already paying, with a card on file."""
    today = today_nairobi()
    subscription = Subscription(
        organization_id=uuid.UUID(owner.user["organization_id"]),
        plan=plan,
        interval=BillingInterval.MONTHLY,
        status=SubscriptionStatus.ACTIVE,
        amount=price_for(plan, annual=False),
        current_period_start=today - timedelta(days=30),
        current_period_end=today - timedelta(days=1),
        next_billing_date=today,
        paystack_authorization_code="AUTH_testcode123",
        billing_email="billing@example.com",
        card_last4="4081",
        card_brand="visa",
    )
    db.add(subscription)
    await db.flush()
    # Every subscription that is really being paid has a paid invoice behind it.
    db.add(
        SubscriptionInvoice(
            organization_id=subscription.organization_id,
            subscription_id=subscription.id,
            reference_code="SUB-FIRST",
            period_start=subscription.current_period_start,
            period_end=subscription.current_period_end,
            amount=subscription.amount,
            status=SubscriptionInvoiceStatus.PAID,
        )
    )
    organization = await db.get(Organization, subscription.organization_id)
    organization.access_source = AccessSource.PAYMENT
    organization.access_until = subscription.current_period_end
    organization.access_grace_days = 7
    await db.commit()
    await db.refresh(subscription)
    return subscription


async def _run_the_nightly_biller(db, monkeypatch) -> None:
    """The task's own body, against this test's session.

    Rows outlive the test that made them, so a run sees other tests' saved
    cards too. Charging is replaced so none of them can reach Paystack.
    """

    async def offline(**kwargs):
        raise paystack_service.PaystackError("Declined")

    monkeypatch.setattr(paystack_service, "charge_authorization", offline)
    captured = []
    monkeypatch.setattr(
        scheduled,
        "run_async",
        lambda work: captured.append(work) or {"charged": 0, "failed": 0, "no_card": 0},
    )
    scheduled.charge_due_subscriptions.run.__wrapped__()
    await captured[0](db)
    await db.commit()


async def _abandoned_checkout(owner: Actor, monkeypatch, *, plan: str = "starter") -> None:
    """Open the Paystack page and never pay."""
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)

    async def fake_init(**kwargs) -> paystack_service.InitializeResult:
        return paystack_service.InitializeResult(
            reference=f"{paystack_service.SUBSCRIPTION_PREFIX}{kwargs['invoice_id']}",
            authorization_url="https://checkout.paystack.com/abc123",
            access_code="abc123",
        )

    monkeypatch.setattr(paystack_service, "initialize_subscription_charge", fake_init)
    response = await owner.post("/api/v1/billing/subscription/checkout", json={"plan": plan})
    assert response.status_code == 200, response.text


async def _organisation(db, owner: Actor) -> Organization:
    organization = await db.get(Organization, uuid.UUID(owner.user["organization_id"]))
    await db.refresh(organization)
    return organization


# ----------------------------------------------------------------- the price list


def test_backend_prices_match_the_published_pricing_page() -> None:
    """The figures here are what the marketing site advertises. Charging
    anything else is a support ticket at best."""
    assert PLAN_PRICES[SubscriptionPlan.STARTER].monthly == Decimal("2000.00")
    assert PLAN_PRICES[SubscriptionPlan.PROFESSIONAL].monthly == Decimal("8000.00")
    assert PLAN_PRICES[SubscriptionPlan.BUSINESS].monthly == Decimal("20000.00")
    # Annual is ten months' money for twelve months' service.
    for plan, price in PLAN_PRICES.items():
        assert price.annual == price.monthly * 10, plan


def test_plans_without_a_self_serve_price_cannot_be_charged() -> None:
    """Defaulting these to zero would silently hand out a paid plan."""
    for plan in (SubscriptionPlan.TRIAL, SubscriptionPlan.ENTERPRISE):
        with pytest.raises(ValueError):
            price_for(plan, annual=False)


# ----------------------------------------------------------------- period maths


def test_a_month_is_a_calendar_month_not_thirty_days() -> None:
    end = subscription_service._period_end(date(2026, 1, 15), BillingInterval.MONTHLY)
    assert end == date(2026, 2, 14)


def test_a_period_starting_on_the_31st_lands_on_the_short_months_last_day() -> None:
    end = subscription_service._period_end(date(2026, 1, 31), BillingInterval.MONTHLY)
    assert end == date(2026, 2, 27)  # the day before 28 Feb, the nearest valid 31st


def test_an_annual_period_runs_a_full_year() -> None:
    end = subscription_service._period_end(date(2026, 3, 1), BillingInterval.ANNUAL)
    assert end == date(2027, 2, 28)


# ----------------------------------------------------------------- checkout


async def test_checkout_does_not_put_anyone_on_a_paid_plan_before_they_pay(
    owner: Actor, db, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)

    async def fake_init(**kwargs) -> paystack_service.InitializeResult:
        return paystack_service.InitializeResult(
            reference=f"{paystack_service.SUBSCRIPTION_PREFIX}{kwargs['invoice_id']}",
            authorization_url="https://checkout.paystack.com/abc123",
            access_code="abc123",
        )

    monkeypatch.setattr(paystack_service, "initialize_subscription_charge", fake_init)

    response = await owner.post(
        "/api/v1/billing/subscription/checkout",
        json={"plan": "professional", "interval": "monthly"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["authorization_url"].startswith("https://checkout.paystack.com/")
    assert Decimal(response.json()["amount"]) == Decimal("8000.00")

    org = await db.get(Organization, uuid.UUID(owner.user["organization_id"]))
    await db.refresh(org)
    assert org.subscription_plan == SubscriptionPlan.TRIAL  # unchanged until paid

    invoice = await db.scalar(
        select(SubscriptionInvoice).where(SubscriptionInvoice.organization_id == org.id)
    )
    assert invoice.status == SubscriptionInvoiceStatus.PENDING


async def test_enterprise_cannot_be_self_served(owner: Actor, monkeypatch) -> None:
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)
    response = await owner.post("/api/v1/billing/subscription/checkout", json={"plan": "enterprise"})
    assert response.status_code == 400


async def test_checkout_is_refused_when_paystack_is_not_configured(owner: Actor, monkeypatch) -> None:
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", None)
    response = await owner.post("/api/v1/billing/subscription/checkout", json={"plan": "starter"})
    assert response.status_code == 503


# ----------------------------------------------------------------- the webhook


async def test_a_subscription_charge_is_not_mistaken_for_rent(
    owner: Actor, client: AsyncClient, db, monkeypatch
) -> None:
    """One webhook serves two ledgers; the reference prefix is what separates
    them. A subscription event must never look for a rent payment."""
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)
    subscription = await _subscribed_org(db, owner)

    invoice = SubscriptionInvoice(
        organization_id=subscription.organization_id,
        subscription_id=subscription.id,
        reference_code="SUB-0001",
        period_start=today_nairobi(),
        period_end=today_nairobi() + timedelta(days=29),
        amount=Decimal("2000.00"),
        status=SubscriptionInvoiceStatus.PENDING,
    )
    reference = f"{paystack_service.SUBSCRIPTION_PREFIX}{uuid.uuid4()}"
    invoice.paystack_reference = reference
    db.add(invoice)
    await db.commit()

    monkeypatch.setattr(
        paystack_service, "verify_transaction", lambda ref: _verify_ok(ref, Decimal("2000.00"))
    )

    body = json.dumps(_charge_body(reference, 2000)).encode()
    response = await client.post(
        "/api/v1/paystack/webhook",
        content=body,
        headers={"x-paystack-signature": _sign(body), "content-type": "application/json"},
    )
    assert response.status_code == 200
    assert response.json()["detail"] == "Subscription invoice paid"


async def _verify_ok(reference: str, amount: Decimal) -> paystack_service.ChargeResult:
    return paystack_service.ChargeResult(reference=reference, success=True, status="success", amount=amount)


async def test_paying_saves_the_card_and_moves_the_organisation_onto_the_plan(
    owner: Actor, db, monkeypatch
) -> None:
    subscription = await _subscribed_org(db, owner, plan=SubscriptionPlan.PROFESSIONAL)
    subscription.paystack_authorization_code = None
    subscription.card_last4 = None
    invoice = SubscriptionInvoice(
        organization_id=subscription.organization_id,
        subscription_id=subscription.id,
        reference_code="SUB-0002",
        period_start=subscription.next_billing_date,
        period_end=subscription_service._period_end(subscription.next_billing_date, BillingInterval.MONTHLY),
        amount=Decimal("8000.00"),
        status=SubscriptionInvoiceStatus.PENDING,
    )
    db.add(invoice)
    await db.commit()
    invoice.subscription = subscription

    await subscription_service.mark_paid(db, invoice, paid_at=None, authorization=_charge_body("ref", 8000))
    await db.commit()

    assert invoice.status == SubscriptionInvoiceStatus.PAID
    assert subscription.paystack_authorization_code == "AUTH_testcode123"
    assert subscription.card_last4 == "4081"
    assert subscription.status == SubscriptionStatus.ACTIVE
    # The next charge is the day after the period just paid for.
    assert subscription.next_billing_date == invoice.period_end + timedelta(days=1)

    org = await db.get(Organization, subscription.organization_id)
    assert org.subscription_plan == SubscriptionPlan.PROFESSIONAL


async def test_a_card_that_cannot_be_reused_is_not_saved(owner: Actor, db) -> None:
    """Only a reusable authorization can pay next month; storing anything else
    would leave the biller charging a token Paystack will reject."""
    assert paystack_service.read_authorization(_charge_body("r", 2000, reusable=False)) is None
    assert paystack_service.read_authorization(_charge_body("r", 2000)) is not None


# ----------------------------------------------------------------- dunning


async def test_a_failed_charge_keeps_the_account_working_during_grace(owner: Actor, db, monkeypatch) -> None:
    subscription = await _subscribed_org(db, owner)

    async def fails(**kwargs):
        raise paystack_service.PaystackError("Insufficient funds")

    monkeypatch.setattr(paystack_service, "charge_authorization", fails)

    outcome = await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
    await db.commit()

    assert outcome == "failed"
    assert subscription.status == SubscriptionStatus.PAST_DUE
    assert subscription.grace_ends_at is not None

    org = await db.get(Organization, subscription.organization_id)
    assert org.is_read_only is False  # still fully usable


async def test_retries_bill_one_month_not_three(owner: Actor, db, monkeypatch) -> None:
    """Three failed attempts are three tries at the same period. Raising a new
    invoice each night would invent debt the customer never incurred."""
    subscription = await _subscribed_org(db, owner)

    async def fails(**kwargs):
        raise paystack_service.PaystackError("Declined")

    monkeypatch.setattr(paystack_service, "charge_authorization", fails)

    for _ in range(3):
        await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
        await db.commit()

    invoices = list(
        await db.scalars(
            select(SubscriptionInvoice).where(
                SubscriptionInvoice.subscription_id == subscription.id,
                SubscriptionInvoice.status != SubscriptionInvoiceStatus.PAID,
            )
        )
    )
    assert len(invoices) == 1
    assert invoices[0].attempts == 3


async def _let_grace_pass(db, subscription: Subscription) -> Organization:
    """Move the paid-until date far enough back that the grace has run out."""
    organization = await db.get(Organization, subscription.organization_id)
    organization.access_until = today_nairobi() - timedelta(days=8)
    await db.commit()
    return organization


async def test_unpaid_past_grace_drops_the_account_to_read_only(owner: Actor, db, monkeypatch) -> None:
    subscription = await _subscribed_org(db, owner)

    async def fails(**kwargs):
        raise paystack_service.PaystackError("Declined")

    monkeypatch.setattr(paystack_service, "charge_authorization", fails)

    for _ in range(subscription_service.MAX_ATTEMPTS):
        await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
        await db.commit()

    assert subscription.status == SubscriptionStatus.LAPSED
    assert (await _let_grace_pass(db, subscription)).is_read_only is True


async def test_a_lapsed_account_can_still_be_read_but_not_written(owner: Actor, db, monkeypatch) -> None:
    """The whole point of read-only: a landlord who stops paying keeps every
    record they ever entered."""
    subscription = await _subscribed_org(db, owner)

    async def fails(**kwargs):
        raise paystack_service.PaystackError("Declined")

    monkeypatch.setattr(paystack_service, "charge_authorization", fails)
    for _ in range(subscription_service.MAX_ATTEMPTS):
        await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
        await db.commit()
    await _let_grace_pass(db, subscription)

    assert (await owner.get("/api/v1/properties")).status_code == 200

    blocked = await owner.post(
        "/api/v1/properties",
        json={"name": "Blocked Court", "address": "Nairobi", "property_type": "residential"},
    )
    assert blocked.status_code == 402


async def test_paying_a_late_invoice_restores_writing(owner: Actor, db, monkeypatch) -> None:
    subscription = await _subscribed_org(db, owner)

    async def fails(**kwargs):
        raise paystack_service.PaystackError("Declined")

    monkeypatch.setattr(paystack_service, "charge_authorization", fails)
    for _ in range(subscription_service.MAX_ATTEMPTS):
        await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
        await db.commit()

    org = await _let_grace_pass(db, subscription)
    assert org.is_read_only is True

    async def succeeds(**kwargs):
        return _ok_charge(Decimal(subscription.amount))

    monkeypatch.setattr(paystack_service, "charge_authorization", succeeds)
    outcome = await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
    await db.commit()

    assert outcome == "charged"
    assert subscription.status == SubscriptionStatus.ACTIVE
    assert subscription.failed_attempts == 0
    await db.refresh(org)
    assert org.is_read_only is False


async def test_a_subscription_with_no_saved_card_cannot_be_charged(owner: Actor, db) -> None:
    subscription = await _subscribed_org(db, owner)
    subscription.paystack_authorization_code = None
    await db.commit()

    outcome = await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
    await db.commit()

    assert outcome == "no_card"
    assert subscription.status == SubscriptionStatus.PAST_DUE


# ----------------------------------------------------------------- never paid


async def test_an_abandoned_checkout_never_makes_the_account_read_only(owner: Actor, db, monkeypatch) -> None:
    """Looking at the payment page is not owing money."""
    await _abandoned_checkout(owner, monkeypatch)

    for _ in range(subscription_service.MAX_ATTEMPTS + 1):
        await _run_the_nightly_biller(db, monkeypatch)

    assert (await _organisation(db, owner)).is_read_only is False


async def test_an_abandoned_checkout_is_not_shown_as_a_subscription(owner: Actor, monkeypatch) -> None:
    """Otherwise the billing page says a card could not be charged."""
    await _abandoned_checkout(owner, monkeypatch)

    response = await owner.get("/api/v1/billing/subscription")

    assert response.status_code == 200
    assert response.json() is None


async def test_a_declined_first_payment_does_not_lock_the_account(owner: Actor, db, monkeypatch) -> None:
    await _abandoned_checkout(owner, monkeypatch)
    invoice = await db.scalar(
        select(SubscriptionInvoice)
        .options(selectinload(SubscriptionInvoice.subscription))
        .where(SubscriptionInvoice.organization_id == uuid.UUID(owner.user["organization_id"]))
    )

    for _ in range(subscription_service.MAX_ATTEMPTS):
        await subscription_service.mark_failed(db, invoice, "Declined")
        await db.commit()

    assert (await _organisation(db, owner)).is_read_only is False


# ----------------------------------------------------------------- changing plan


async def test_an_abandoned_upgrade_does_not_change_what_the_card_is_charged(
    owner: Actor, db, monkeypatch
) -> None:
    """The card was saved for one price. Looking at another must not move it."""
    subscription = await _subscribed_org(db, owner, plan=SubscriptionPlan.STARTER)
    await _abandoned_checkout(owner, monkeypatch, plan="business")
    await db.refresh(subscription)
    charged: list[Decimal] = []

    async def charge(**kwargs):
        charged.append(kwargs["amount"])
        return _ok_charge(kwargs["amount"])

    monkeypatch.setattr(paystack_service, "charge_authorization", charge)

    await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
    await db.commit()

    assert charged == [Decimal("2000.00")]
    assert subscription.plan == SubscriptionPlan.STARTER
    assert (await _organisation(db, owner)).subscription_plan == SubscriptionPlan.STARTER


async def test_a_paid_upgrade_moves_the_plan_and_the_price(owner: Actor, db, monkeypatch) -> None:
    subscription = await _subscribed_org(db, owner, plan=SubscriptionPlan.STARTER)
    await _abandoned_checkout(owner, monkeypatch, plan="business")
    invoice = await db.scalar(
        select(SubscriptionInvoice)
        .options(selectinload(SubscriptionInvoice.subscription))
        .where(
            SubscriptionInvoice.subscription_id == subscription.id,
            SubscriptionInvoice.status == SubscriptionInvoiceStatus.PENDING,
        )
        .execution_options(populate_existing=True)
    )

    await subscription_service.mark_paid(db, invoice, paid_at=None)
    await db.commit()

    assert invoice.subscription.plan == SubscriptionPlan.BUSINESS
    assert invoice.subscription.amount == Decimal("20000.00")
    assert (await _organisation(db, owner)).subscription_plan == SubscriptionPlan.BUSINESS


async def test_a_declined_upgrade_does_not_count_against_a_paid_up_account(
    owner: Actor, db, monkeypatch
) -> None:
    subscription = await _subscribed_org(db, owner)
    await _abandoned_checkout(owner, monkeypatch, plan="business")
    invoice = await db.scalar(
        select(SubscriptionInvoice)
        .options(selectinload(SubscriptionInvoice.subscription))
        .where(
            SubscriptionInvoice.subscription_id == subscription.id,
            SubscriptionInvoice.status == SubscriptionInvoiceStatus.PENDING,
        )
        .execution_options(populate_existing=True)
    )

    for _ in range(subscription_service.MAX_ATTEMPTS):
        await subscription_service.mark_failed(db, invoice, "Declined")
        await db.commit()

    assert invoice.subscription.status == SubscriptionStatus.ACTIVE
    assert (await _organisation(db, owner)).is_read_only is False


# ----------------------------------------------------------------- cancelling


async def _cancelled_org(db, owner: Actor, *, paid_until: date) -> Subscription:
    subscription = await _subscribed_org(db, owner)
    subscription.current_period_end = paid_until
    subscription.next_billing_date = paid_until + timedelta(days=1)
    subscription.status = SubscriptionStatus.CANCELLED
    subscription.cancelled_at = datetime.now(UTC)
    organization = await _organisation(db, owner)
    organization.subscription_plan = subscription.plan
    organization.trial_ends_at = None
    # Cancelling leaves the paid days and takes away the grace.
    organization.access_until = paid_until
    organization.access_grace_days = 0
    await db.commit()
    return subscription


async def test_a_cancelled_subscription_ends_with_the_paid_period(owner: Actor, db, monkeypatch) -> None:
    await _cancelled_org(db, owner, paid_until=today_nairobi() - timedelta(days=1))

    await _run_the_nightly_biller(db, monkeypatch)

    assert (await _organisation(db, owner)).is_read_only is True


async def test_a_cancelled_subscription_works_to_the_last_paid_day(owner: Actor, db, monkeypatch) -> None:
    await _cancelled_org(db, owner, paid_until=today_nairobi())

    await _run_the_nightly_biller(db, monkeypatch)

    assert (await _organisation(db, owner)).is_read_only is False


async def test_paying_again_after_cancelling_restores_the_account(owner: Actor, db, monkeypatch) -> None:
    subscription = await _cancelled_org(db, owner, paid_until=today_nairobi() - timedelta(days=1))
    await _run_the_nightly_biller(db, monkeypatch)
    today = today_nairobi()
    invoice = SubscriptionInvoice(
        organization_id=subscription.organization_id,
        subscription_id=subscription.id,
        reference_code="SUB-AGAIN",
        plan=SubscriptionPlan.STARTER,
        interval=BillingInterval.MONTHLY,
        period_start=today,
        period_end=today + timedelta(days=29),
        amount=subscription.amount,
        status=SubscriptionInvoiceStatus.PENDING,
    )
    invoice.subscription = subscription
    db.add(invoice)

    await subscription_service.mark_paid(db, invoice, paid_at=None)
    await db.commit()

    assert subscription.status == SubscriptionStatus.ACTIVE
    assert subscription.cancelled_at is None
    assert (await _organisation(db, owner)).is_read_only is False


# ----------------------------------------------------------------- scheduling


def test_the_biller_is_on_the_beat_schedule() -> None:
    from app.tasks.celery_app import celery_app

    scheduled = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert "rentflow.charge_due_subscriptions" in scheduled
