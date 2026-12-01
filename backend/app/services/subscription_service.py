"""RentFlow's own subscription billing (Sprint 27, US-113).

The shape of it:

  * an organisation picks a plan and pays once through Paystack's hosted page,
    which saves a card;
  * every renewal after that is charged server-side against the saved card by
    the nightly biller, with no customer present;
  * a failed charge starts a dunning window rather than cutting access — the
    account keeps working until `grace_ends_at`, then drops to read-only.

Read-only, never deleted: the same rule an expired trial follows. A landlord who
stops paying keeps every tenant, lease and receipt they ever entered; the data
just stops growing until they settle. Losing a landlord's records over a failed
card would be indefensible.
"""

import enum
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.access import AccessSource, AccessState, today_nairobi
from app.core.plans import Quote, price_for, quote
from app.models.organization import Organization, SubscriptionPlan
from app.models.subscription import (
    BillingInterval,
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.models.user import User
from app.services import (
    access_service,
    audit_service,
    paystack_service,
    reference_service,
    unit_count_service,
)

logger = logging.getLogger("rentflow.subscription")

# How long an account keeps working after a charge fails. Long enough to notice
# an expired card and fix it, short enough that free service is not indefinite.
GRACE_DAYS = 7

# Retries inside the grace window, one per nightly run. After this the
# subscription lapses whether or not the grace date has arrived.
MAX_ATTEMPTS = 3


def _period_end(start: date, interval: BillingInterval) -> date:
    """The last day covered by one period beginning on `start`.

    Month arithmetic by calendar, not by 30 days: a subscription started on the
    15th renews on the 15th. A start day with no counterpart in the next month
    (the 31st) lands on that month's last day and stays there.
    """
    if interval == BillingInterval.ANNUAL:
        try:
            return start.replace(year=start.year + 1) - timedelta(days=1)
        except ValueError:  # 29 February
            return start.replace(year=start.year + 1, day=28) - timedelta(days=1)

    month = start.month + 1
    year = start.year + (month > 12)
    month = month - 12 if month > 12 else month
    day = start.day
    while True:
        try:
            return date(year, month, day) - timedelta(days=1)
        except ValueError:
            day -= 1


async def get_subscription(db: AsyncSession, organization_id: uuid.UUID) -> Subscription | None:
    return await db.scalar(select(Subscription).where(Subscription.organization_id == organization_id))


async def has_paid(db: AsyncSession, subscription_id: uuid.UUID) -> bool:
    """Whether any money has ever arrived for this subscription.

    The row is created when checkout opens, so until the first payment it means
    only that someone looked at the payment page: it owes nothing.
    """
    found = await db.scalar(
        select(SubscriptionInvoice.id)
        .where(
            SubscriptionInvoice.subscription_id == subscription_id,
            SubscriptionInvoice.status == SubscriptionInvoiceStatus.PAID,
        )
        .limit(1)
    )
    return found is not None


def _has_a_payment():
    return (
        select(SubscriptionInvoice.id)
        .where(
            SubscriptionInvoice.subscription_id == Subscription.id,
            SubscriptionInvoice.status == SubscriptionInvoiceStatus.PAID,
        )
        .exists()
    )


async def due_for_renewal(db: AsyncSession, today: date) -> list[Subscription]:
    rows = await db.scalars(
        select(Subscription)
        .join(Organization, Organization.id == Subscription.organization_id)
        .where(
            Subscription.status.in_([SubscriptionStatus.ACTIVE, SubscriptionStatus.PAST_DUE]),
            Subscription.next_billing_date <= today,
            # No card is charged for a gifted account, and someone who pays by
            # M-PESA has no card to charge.
            Organization.access_source != AccessSource.GIFT,
            Subscription.paystack_authorization_code.is_not(None),
            _has_a_payment(),
        )
    )
    return list(rows)


async def _next_invoice(
    db: AsyncSession,
    subscription: Subscription,
    period_start: date,
    period_end: date,
    *,
    amount: Decimal,
    plan: SubscriptionPlan | None = None,
    interval: BillingInterval | None = None,
) -> SubscriptionInvoice:
    code = await reference_service.generate_reference(
        db, SubscriptionInvoice, subscription.organization_id, "SUB"
    )
    invoice = SubscriptionInvoice(
        organization_id=subscription.organization_id,
        subscription_id=subscription.id,
        reference_code=code,
        period_start=period_start,
        period_end=period_end,
        amount=amount,
        plan=plan,
        interval=interval,
        status=SubscriptionInvoiceStatus.PENDING,
    )
    db.add(invoice)
    await db.flush()
    return invoice


async def start_checkout(
    db: AsyncSession,
    organization: Organization,
    actor: User,
    *,
    plan: SubscriptionPlan,
    interval: BillingInterval,
    callback_url: str,
) -> tuple[SubscriptionInvoice, str, Quote]:
    """Open the first charge for a plan and return where to send the customer.

    The subscription row is created up front but stays inactive until the
    webhook confirms payment — nobody is on a paid plan because they opened a
    checkout page.
    """
    if not paystack_service.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Card billing is not enabled on this deployment",
        )
    if organization.access_state == AccessState.GIFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your account is free of charge right now. There is nothing to pay.",
        )
    units = await unit_count_service.billable_units(db, organization.id)
    try:
        price = quote(plan, annual=interval == BillingInterval.ANNUAL, units=units)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{plan.value.title()} is not a self-serve plan — talk to us about a quote",
        ) from exc

    email = actor.email
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add an email address to your profile before subscribing",
        )

    today = today_nairobi()
    period_end = _period_end(today, interval)

    subscription = await get_subscription(db, organization.id)
    if subscription is None:
        subscription = Subscription(
            organization_id=organization.id,
            plan=plan,
            interval=interval,
            status=SubscriptionStatus.PAST_DUE,
            # The plan's own price: extras are counted afresh each renewal.
            amount=price.base,
            current_period_start=today,
            current_period_end=period_end,
            next_billing_date=today,
        )
        db.add(subscription)
        await db.flush()

    # An existing subscription is left alone: the choice travels on the invoice
    # and takes effect when this charge succeeds, not before.
    invoice = await _next_invoice(
        db, subscription, today, period_end, amount=price.total, plan=plan, interval=interval
    )

    try:
        result = await paystack_service.initialize_subscription_charge(
            email=email,
            amount=price.total,
            invoice_id=invoice.id,
            organization_id=organization.id,
            callback_url=callback_url,
        )
    except paystack_service.PaystackError as exc:
        invoice.status = SubscriptionInvoiceStatus.FAILED
        invoice.failure_reason = str(exc)[:500]
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Could not start checkout: {exc}"
        ) from exc

    invoice.paystack_reference = result.reference
    subscription.billing_email = email

    audit_service.record(
        db,
        organization_id=organization.id,
        action="subscription.checkout_started",
        entity_type="subscription",
        entity_id=subscription.id,
        actor=actor,
        summary=(
            f"Checkout opened for {plan.value} ({interval.value}), KES {price.total}"
            f" including {price.extra_units} extra unit(s)"
        ),
    )
    await db.commit()
    await db.refresh(invoice)
    return invoice, result.authorization_url, price


class Outcome(str, enum.Enum):
    """What happened when a charge was checked with Paystack."""

    PAID = "Subscription invoice paid"
    ALREADY_PAID = "Subscription invoice already paid"
    DECLINED = "Subscription charge failed"
    PENDING = "Payment still pending"
    SHORT = "Paid less than asked"
    UNREACHABLE = "Verification against Paystack failed"
    UNKNOWN = "No matching subscription invoice"


async def confirm_charge(db: AsyncSession, reference: str, *, body: dict | None = None) -> Outcome:
    """Ask Paystack about a charge and apply the answer, once.

    The webhook, the nightly re-check and the renewal job all come through here.
    The invoice row is locked first, so two of them arriving together cannot
    both apply the same money. Commits.
    """
    invoice = await db.scalar(
        select(SubscriptionInvoice)
        .options(selectinload(SubscriptionInvoice.subscription))
        .where(SubscriptionInvoice.paystack_reference == reference)
        .with_for_update(of=SubscriptionInvoice)
        .execution_options(populate_existing=True)
    )
    if invoice is None:
        return Outcome.UNKNOWN
    outcome = await _apply_charge(db, invoice, reference, body)
    await db.commit()
    return outcome


async def _apply_charge(
    db: AsyncSession, invoice: SubscriptionInvoice, reference: str, body: dict | None
) -> Outcome:
    if invoice.status == SubscriptionInvoiceStatus.PAID:
        return Outcome.ALREADY_PAID

    try:
        verification = await paystack_service.verify_transaction(reference)
    except paystack_service.PaystackUnknownReference:
        return Outcome.UNKNOWN
    except paystack_service.PaystackError as exc:
        logger.warning("Could not verify subscription charge %s: %s", reference, exc)
        return Outcome.UNREACHABLE

    if not verification.success:
        if verification.status in paystack_service.UNFINISHED_STATUSES:
            return Outcome.PENDING
        if invoice.status != SubscriptionInvoiceStatus.FAILED:
            await mark_failed(db, invoice, verification.gateway_response or verification.status)
        return Outcome.DECLINED

    if verification.amount is None or verification.amount < invoice.amount:
        audit_service.record(
            db,
            organization_id=invoice.organization_id,
            action="subscription.short_payment",
            entity_type="subscription_invoice",
            entity_id=invoice.id,
            summary=(
                f"{invoice.reference_code}: Paystack confirmed KES {verification.amount},"
                f" KES {invoice.amount} was asked. Nothing was applied."
            ),
        )
        return Outcome.SHORT

    await mark_paid(
        db,
        invoice,
        paid_at=verification.paid_at,
        authorization=body or {"authorization": verification.authorization},
    )
    # The latest payment decides renewal. Only a card can be charged again, and
    # someone who has just paid by M-PESA must not have an old card charged too.
    if verification.channel and verification.channel != "card":
        subscription = invoice.subscription
        subscription.paystack_authorization_code = None
        subscription.card_last4 = None
        subscription.card_brand = None
    return Outcome.PAID


async def mark_paid(
    db: AsyncSession,
    invoice: SubscriptionInvoice,
    *,
    paid_at: datetime | None,
    authorization: dict | None = None,
) -> None:
    """Settle an invoice and roll the subscription on to its next period."""
    subscription = invoice.subscription
    invoice.status = SubscriptionInvoiceStatus.PAID
    invoice.paid_at = paid_at or datetime.now(UTC)
    invoice.failure_reason = None

    organization = await db.get(Organization, subscription.organization_id)
    # A checkout pays for the days after whatever the account already holds. A
    # renewal keeps the period it was raised for.
    if invoice.plan is not None and invoice.interval is not None and organization is not None:
        invoice.period_start = access_service.next_period_start(organization, today_nairobi())
        invoice.period_end = _period_end(invoice.period_start, invoice.interval)
    elif (
        organization is not None
        and organization.access_source == AccessSource.PAYMENT
        and organization.access_until is not None
        and organization.access_until >= invoice.period_start
    ):
        # A renewal confirmed late, after its days were paid some other way:
        # it buys the time after them instead, and no date moves backwards.
        invoice.period_start = organization.access_until + timedelta(days=1)
        invoice.period_end = _period_end(invoice.period_start, subscription.interval)

    # A card is only saved on the hosted-page charge; renewals reuse it.
    if authorization:
        saved = paystack_service.read_authorization(authorization)
        if saved:
            subscription.paystack_authorization_code = saved["authorization_code"]
            subscription.card_last4 = saved["last4"] or None
            subscription.card_brand = saved["brand"] or None

    # A running gift is not undone by money arriving: a renewal confirmed late,
    # or anything at all once the account is free forever.
    if (
        organization is not None
        and organization.access_state == AccessState.GIFT
        and (organization.access_until is None or invoice.plan is None)
    ):
        _bank_during_gift(db, organization, subscription, invoice)
        return

    if invoice.plan is not None and invoice.interval is not None:
        subscription.plan = invoice.plan
        subscription.interval = invoice.interval
        subscription.amount = price_for(invoice.plan, annual=invoice.interval == BillingInterval.ANNUAL)
    # Only a new checkout undoes a cancellation. A renewal that was already on
    # its way when the customer cancelled still buys its period, nothing more.
    stays_cancelled = invoice.plan is None and subscription.status == SubscriptionStatus.CANCELLED
    if not stays_cancelled:
        subscription.status = SubscriptionStatus.ACTIVE
        subscription.cancelled_at = None
    subscription.failed_attempts = 0
    subscription.grace_ends_at = None
    subscription.current_period_start = invoice.period_start
    subscription.current_period_end = invoice.period_end
    subscription.next_billing_date = invoice.period_end + timedelta(days=1)

    if organization is not None:
        access_service.grant_paid(organization, until=invoice.period_end)
        if stays_cancelled:
            access_service.end_with_paid_period(organization)
        # The plan on the organisation is what the rest of the app gates on
        # (storage limits, feature checks), so it only moves once money lands.
        organization.subscription_plan = subscription.plan
        organization.trial_ends_at = None

    audit_service.record(
        db,
        organization_id=subscription.organization_id,
        action="subscription.invoice_paid",
        entity_type="subscription_invoice",
        entity_id=invoice.id,
        summary=(
            f"{invoice.reference_code} paid — KES {invoice.amount} for "
            f"{invoice.period_start} to {invoice.period_end}"
        ),
    )


def _bank_during_gift(
    db: AsyncSession,
    organization: Organization,
    subscription: Subscription,
    invoice: SubscriptionInvoice,
) -> None:
    """Record money that arrived while the account is free.

    A one-year gift gets the paid period added after it. A forever gift has no
    "after", so the payment is flagged for a refund. Either way card charging
    stays stopped.
    """
    if organization.access_until is not None:
        invoice.period_start = organization.access_until + timedelta(days=1)
        invoice.period_end = _period_end(invoice.period_start, invoice.interval or subscription.interval)
        organization.access_until = invoice.period_end
        subscription.current_period_start = invoice.period_start
        subscription.current_period_end = invoice.period_end
        outcome = f"added after the free access, now until {invoice.period_end}"
    else:
        outcome = "the account is free forever, so a refund may be due"

    subscription.status = SubscriptionStatus.CANCELLED
    subscription.cancelled_at = subscription.cancelled_at or datetime.now(UTC)
    subscription.failed_attempts = 0
    subscription.grace_ends_at = None
    audit_service.record(
        db,
        organization_id=organization.id,
        action="subscription.paid_during_gift",
        entity_type="subscription_invoice",
        entity_id=invoice.id,
        summary=f"{invoice.reference_code} (KES {invoice.amount}) paid while free: {outcome}",
    )


async def mark_failed(db: AsyncSession, invoice: SubscriptionInvoice, reason: str) -> None:
    """Record a failed attempt and move the subscription along its dunning path."""
    subscription = invoice.subscription
    invoice.status = SubscriptionInvoiceStatus.FAILED
    invoice.failure_reason = reason[:500]
    invoice.attempts += 1

    # A declined checkout is a sale that did not happen. Only a renewal of
    # something already being paid for can fall into arrears.
    if invoice.plan is not None or not await has_paid(db, subscription.id):
        audit_service.record(
            db,
            organization_id=subscription.organization_id,
            action="subscription.charge_failed",
            entity_type="subscription_invoice",
            entity_id=invoice.id,
            summary=f"Payment for {invoice.reference_code} failed: {reason[:200]}",
        )
        return

    subscription.failed_attempts += 1
    if subscription.grace_ends_at is None:
        subscription.grace_ends_at = today_nairobi() + timedelta(days=GRACE_DAYS)

    out_of_road = subscription.failed_attempts >= MAX_ATTEMPTS or today_nairobi() > subscription.grace_ends_at
    # LAPSED only stops the retries. Whether the account can still write is
    # decided by its paid-until date and grace.
    subscription.status = SubscriptionStatus.LAPSED if out_of_road else SubscriptionStatus.PAST_DUE

    audit_service.record(
        db,
        organization_id=subscription.organization_id,
        action="subscription.charge_failed",
        entity_type="subscription_invoice",
        entity_id=invoice.id,
        summary=(
            f"Attempt {subscription.failed_attempts} on {invoice.reference_code} failed: {reason[:200]}"
        ),
    )


async def charge_due_subscription(db: AsyncSession, subscription: Subscription, today: date) -> str:
    """Attempt one renewal. Returns a short word for what happened, for the log.

    Reuses the period's existing unpaid invoice rather than raising a new one on
    every retry, so three failed attempts are three attempts on one month — not
    three months of debt. An attempt with no clear answer is settled with
    Paystack before anything is charged again.
    """
    # Read again: a gift or a cancellation may have landed since the due list.
    await db.refresh(subscription, attribute_names=["status"])
    organization = await db.get(Organization, subscription.organization_id, populate_existing=True)
    if subscription.status == SubscriptionStatus.CANCELLED or (
        organization is not None and organization.access_source == AccessSource.GIFT
    ):
        return "skipped"

    if not subscription.has_saved_card:
        await mark_failed_without_invoice(db, subscription, "No saved card to charge")
        return "no_card"

    period_start = subscription.next_billing_date
    period_end = _period_end(period_start, subscription.interval)

    invoice = await db.scalar(
        select(SubscriptionInvoice).where(
            SubscriptionInvoice.subscription_id == subscription.id,
            SubscriptionInvoice.period_start == period_start,
            SubscriptionInvoice.status != SubscriptionInvoiceStatus.PAID,
            # Never an unfinished checkout, which may be for another price.
            SubscriptionInvoice.plan.is_(None),
        )
    )
    if invoice is None:
        amount = await _renewal_amount(db, subscription, period_start)
        invoice = await _next_invoice(db, subscription, period_start, period_end, amount=amount)
    invoice.subscription = subscription

    if invoice.status == SubscriptionInvoiceStatus.PENDING and invoice.paystack_reference:
        earlier = await confirm_charge(db, invoice.paystack_reference)
        if earlier in (Outcome.PAID, Outcome.ALREADY_PAID):
            return "charged"
        if earlier == Outcome.DECLINED:
            return "failed"
        # UNKNOWN means it never reached Paystack, so it is safe to send.
        if earlier != Outcome.UNKNOWN:
            return "waiting"

    # A fresh reference per attempt: Paystack rejects a reused one, and a retry
    # is a genuinely new charge against the same month.
    reference = f"{paystack_service.SUBSCRIPTION_PREFIX}{invoice.id}-{invoice.attempts + 1}"
    invoice.paystack_reference = reference
    invoice.status = SubscriptionInvoiceStatus.PENDING
    # Saved before the call, so a crash cannot lose track of money that moved.
    await db.commit()

    try:
        result = await paystack_service.charge_authorization(
            email=subscription.billing_email or "",
            amount=Decimal(invoice.amount),
            authorization_code=subscription.paystack_authorization_code or "",
            reference=reference,
        )
    except paystack_service.PaystackUnreachable as exc:
        logger.warning("No answer for renewal %s: %s", reference, exc)
        return "waiting"
    except paystack_service.PaystackError as exc:
        await mark_failed(db, invoice, str(exc))
        return "failed"

    if not result.success:
        if result.status in paystack_service.UNFINISHED_STATUSES:
            return "waiting"
        await mark_failed(db, invoice, result.gateway_response or result.status)
        return "failed"

    await mark_paid(db, invoice, paid_at=result.paid_at)
    return "charged"


async def _renewal_amount(db: AsyncSession, subscription: Subscription, period_start: date) -> Decimal:
    """The plan price, plus extra units if the customer was told about this renewal.

    Never more than they were told: units added since wait for the next notice.
    Units removed since lower the charge.
    """
    told = subscription.renewal_noticed_amount
    if subscription.renewal_noticed_for != period_start or told is None:
        return subscription.amount
    units = await unit_count_service.billable_units(db, subscription.organization_id)
    price = quote(subscription.plan, annual=subscription.interval == BillingInterval.ANNUAL, units=units)
    return max(subscription.amount, min(told, subscription.amount + price.extra_cost))


async def mark_failed_without_invoice(db: AsyncSession, subscription: Subscription, reason: str) -> None:
    """Dunning for a subscription that cannot even be attempted."""
    subscription.failed_attempts += 1
    if subscription.grace_ends_at is None:
        subscription.grace_ends_at = today_nairobi() + timedelta(days=GRACE_DAYS)
    if subscription.failed_attempts >= MAX_ATTEMPTS or today_nairobi() > subscription.grace_ends_at:
        subscription.status = SubscriptionStatus.LAPSED
    else:
        subscription.status = SubscriptionStatus.PAST_DUE

    audit_service.record(
        db,
        organization_id=subscription.organization_id,
        action="subscription.charge_failed",
        entity_type="subscription",
        entity_id=subscription.id,
        summary=f"Renewal could not be attempted: {reason}",
    )


async def cancel(db: AsyncSession, subscription: Subscription, actor: User) -> Subscription:
    """Stop future charges. Access runs to the end of the paid period."""
    subscription.status = SubscriptionStatus.CANCELLED
    subscription.cancelled_at = datetime.now(UTC)
    organization = await db.get(Organization, subscription.organization_id)
    if organization is not None:
        access_service.end_with_paid_period(organization)
    audit_service.record(
        db,
        organization_id=subscription.organization_id,
        action="subscription.cancelled",
        entity_type="subscription",
        entity_id=subscription.id,
        actor=actor,
        summary=f"Cancelled; access runs to {subscription.current_period_end}",
    )
    await db.commit()
    await db.refresh(subscription)
    return subscription
