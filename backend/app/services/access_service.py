"""Writing an account's paid-until date.

Sign-up, payment, cancelling and gifts are the only things that move it. The
rules for reading it are in `app.core.access`.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import (
    GRACE_AFTER_GIFT,
    GRACE_AFTER_PAYMENT,
    GRACE_NONE,
    AccessSource,
    last_day_of_a_year_from,
    nairobi_date,
    today_nairobi,
)
from app.models.organization import Organization
from app.models.subscription import (
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.models.user import User
from app.services import audit_service


def start_trial(organization: Organization, *, days: int) -> None:
    organization.trial_ends_at = datetime.now(UTC) + timedelta(days=days)
    organization.access_source = AccessSource.TRIAL
    organization.access_until = nairobi_date(organization.trial_ends_at)
    organization.access_grace_days = GRACE_NONE


def read_only_reason(organization: Organization) -> str:
    """What to tell someone whose save has just been refused."""
    if organization.access_source == AccessSource.TRIAL:
        return "Your free trial has ended. Upgrade your plan to add or change data."
    if organization.access_source == AccessSource.GIFT:
        return "Your free access has ended. Choose a plan to add or change data."
    if organization.access_grace_days == GRACE_NONE:
        return "Your subscription has ended. Choose a plan to add or change data."
    return "Your subscription is unpaid. Settle it to add or change data."


def next_period_start(organization: Organization, today: date) -> date:
    """The first day a new payment should cover, so none already held is lost."""
    if organization.access_until is None:
        return today
    return max(today, organization.access_until + timedelta(days=1))


def grant_paid(organization: Organization, *, until: date) -> None:
    """Money has arrived for a period ending on `until`. Never moves the date back."""
    if organization.access_source == AccessSource.GIFT and organization.access_until is None:
        return
    organization.access_source = AccessSource.PAYMENT
    organization.access_until = max(organization.access_until or until, until)
    organization.access_grace_days = GRACE_AFTER_PAYMENT


def end_with_paid_period(organization: Organization) -> None:
    """The customer chose to stop, so there is no grace after the last paid day."""
    if organization.access_source == AccessSource.PAYMENT:
        organization.access_grace_days = GRACE_NONE


async def give_gift(
    db: AsyncSession,
    organization: Organization,
    staff: User,
    *,
    duration: Literal["year", "forever"],
    reason: str,
    request: Request | None = None,
) -> None:
    """Free use of everything, for a year or with no end."""
    await _refuse_the_staff_organisation(db, organization)

    before = _snapshot(organization)
    until: date | None = None
    if duration == "year":
        today = today_nairobi()
        # Days already paid for come first; trial days are free anyway.
        paid = organization.access_source == AccessSource.PAYMENT
        until = last_day_of_a_year_from(next_period_start(organization, today) if paid else today)

    organization.access_source = AccessSource.GIFT
    organization.access_until = until
    organization.access_grace_days = GRACE_AFTER_GIFT

    # Nobody is charged for something they are being given.
    subscription = await db.scalar(
        select(Subscription).where(Subscription.organization_id == organization.id)
    )
    if subscription is not None and subscription.status in (
        SubscriptionStatus.ACTIVE,
        SubscriptionStatus.PAST_DUE,
    ):
        subscription.status = SubscriptionStatus.CANCELLED
        subscription.cancelled_at = datetime.now(UTC)

    length = "forever" if until is None else f"until {until}"
    audit_service.record(
        db,
        organization_id=organization.id,
        action="organization.gift_given",
        entity_type="organization",
        entity_id=organization.id,
        actor=staff,
        summary=f"RentFlow staff gave free access {length}: {reason}",
        changes=audit_service.diff(before, _snapshot(organization)),
        request=request,
    )
    await db.commit()


async def end_gift(
    db: AsyncSession,
    organization: Organization,
    staff: User,
    *,
    reason: str,
    request: Request | None = None,
) -> None:
    """Stop a running gift. Nobody is cut off at once, and paid days are not lost."""
    await _refuse_the_staff_organisation(db, organization)
    today = today_nairobi()
    running = organization.access_source == AccessSource.GIFT and (
        organization.access_until is None or organization.access_until >= today
    )
    if not running:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This account has no gift to end")

    before = _snapshot(organization)
    # Money paid for days still ahead comes back into force, unless the ordinary
    # fourteen days of grace would leave the account working for longer.
    paid_until = await db.scalar(
        select(func.max(SubscriptionInvoice.period_end)).where(
            SubscriptionInvoice.organization_id == organization.id,
            SubscriptionInvoice.status == SubscriptionInvoiceStatus.PAID,
        )
    )
    last_day_of_gift_grace = today + timedelta(days=GRACE_AFTER_GIFT - 1)
    if (
        paid_until is not None
        and paid_until >= today
        and paid_until + timedelta(days=GRACE_AFTER_PAYMENT) >= last_day_of_gift_grace
    ):
        organization.access_source = AccessSource.PAYMENT
        organization.access_until = paid_until
        organization.access_grace_days = GRACE_AFTER_PAYMENT
    else:
        organization.access_until = today - timedelta(days=1)
        organization.access_grace_days = GRACE_AFTER_GIFT
    audit_service.record(
        db,
        organization_id=organization.id,
        action="organization.gift_ended",
        entity_type="organization",
        entity_id=organization.id,
        actor=staff,
        summary=f"RentFlow staff ended the free access: {reason}",
        changes=audit_service.diff(before, _snapshot(organization)),
        request=request,
    )
    await db.commit()


async def is_staff_organisation(db: AsyncSession, organization_id: uuid.UUID) -> bool:
    found = await db.scalar(
        select(User.id)
        .where(User.organization_id == organization_id, User.is_platform_staff.is_(True))
        .limit(1)
    )
    return found is not None


async def _refuse_the_staff_organisation(db: AsyncSession, organization: Organization) -> None:
    if await is_staff_organisation(db, organization.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="The staff organisation does not need a gift"
        )


def _snapshot(organization: Organization) -> dict[str, str | None]:
    return {
        "access_source": organization.access_source.value,
        "access_until": str(organization.access_until) if organization.access_until else None,
    }
