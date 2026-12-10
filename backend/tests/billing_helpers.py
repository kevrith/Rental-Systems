"""Subscriptions and unconfirmed invoices for the payment tests."""

import uuid
from datetime import timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import today_nairobi
from app.core.plans import ADDONS
from app.models.organization import SubscriptionPlan
from app.models.organization_addon import OrganizationAddon
from app.models.subscription import (
    BillingInterval,
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.services import paystack_service
from tests.conftest import Actor
from tests.test_subscription_billing import _subscribed_org


async def saved_card_org(db: AsyncSession, owner: Actor) -> Subscription:
    """Paying Starter by card, renewing today."""
    return await _subscribed_org(db, owner)


async def pending_checkout(
    db: AsyncSession,
    owner: Actor,
    *,
    subscription: Subscription | None = None,
    amount: str = "2000.00",
) -> SubscriptionInvoice:
    """A checkout that has been sent to Paystack and not yet confirmed."""
    organization_id = uuid.UUID(owner.user["organization_id"])
    today = today_nairobi()
    end = today + timedelta(days=29)
    if subscription is None:
        subscription = Subscription(
            organization_id=organization_id,
            plan=SubscriptionPlan.STARTER,
            interval=BillingInterval.MONTHLY,
            status=SubscriptionStatus.PAST_DUE,
            amount=Decimal("2000.00"),
            current_period_start=today,
            current_period_end=end,
            next_billing_date=today,
        )
        db.add(subscription)
        await db.flush()
    invoice = SubscriptionInvoice(
        organization_id=organization_id,
        subscription_id=subscription.id,
        reference_code=f"SUB-{uuid.uuid4().hex[:8]}",
        period_start=today,
        period_end=end,
        amount=Decimal(amount),
        plan=SubscriptionPlan.STARTER,
        interval=BillingInterval.MONTHLY,
        status=SubscriptionInvoiceStatus.PENDING,
        paystack_reference=f"{paystack_service.SUBSCRIPTION_PREFIX}{uuid.uuid4()}",
    )
    db.add(invoice)
    await db.commit()
    return invoice


async def switch_on(db: AsyncSession, organization_id: uuid.UUID, key: str = "analytics") -> None:
    """An add-on staff have already switched on, at today's list price."""
    db.add(
        OrganizationAddon(
            organization_id=organization_id,
            addon=key,
            monthly_price=ADDONS[key].monthly,
            started_on=today_nairobi(),
        )
    )
    await db.commit()
