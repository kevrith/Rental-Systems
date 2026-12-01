"""Writing an account's paid-until date.

Sign-up, payment, cancelling and gifts are the only things that move it. The
rules for reading it are in `app.core.access`.
"""

from datetime import UTC, date, datetime, timedelta

from app.core.access import (
    GRACE_AFTER_PAYMENT,
    GRACE_NONE,
    AccessSource,
    nairobi_date,
)
from app.models.organization import Organization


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
