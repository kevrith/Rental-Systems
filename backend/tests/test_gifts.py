"""Free access given by staff: for one year or forever."""

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.core.access import (
    AccessSource,
    AccessState,
    grace_ends_on,
    last_day_of_a_year_from,
    today_nairobi,
)
from app.core.config import settings
from app.models.audit import AuditLog
from app.models.subscription import SubscriptionStatus
from app.services import paystack_service, subscription_service
from tests.access_helpers import organisation, set_access
from tests.conftest import Actor, make_platform_staff
from tests.test_paystack import SECRET_KEY
from tests.test_subscription_billing import _subscribed_org


@pytest.fixture
async def staff(db, other_owner: Actor) -> Actor:
    await make_platform_staff(db, other_owner)
    return other_owner


def _url(owner: Actor, suffix: str = "") -> str:
    return f"/api/v1/internal/organizations/{owner.user['organization_id']}/gift{suffix}"


async def _give(staff: Actor, owner: Actor, duration: str = "forever", reason: str = "First adopter"):
    return await staff.post(_url(owner), json={"duration": duration, "reason": reason})


async def _end(staff: Actor, owner: Actor):
    return await staff.post(_url(owner, "/end"), json={"reason": "Asked to stop"})


async def _audit_row(db, action: str, owner: Actor) -> AuditLog:
    return (
        await db.scalars(
            select(AuditLog).where(
                AuditLog.action == action,
                AuditLog.organization_id == uuid.UUID(owner.user["organization_id"]),
            )
        )
    ).one()


# ----------------------------------------------------------------- giving


async def test_a_year_gift_counts_from_today_on_a_trial(staff: Actor, owner: Actor, db) -> None:
    response = await _give(staff, owner, "year", "Helping us test")

    assert response.status_code == 200, response.text
    organization = await organisation(db, owner)
    assert organization.access_source == AccessSource.GIFT
    assert organization.access_until == last_day_of_a_year_from(today_nairobi())
    assert organization.access_grace_days == 14
    assert response.json() == {
        "access_state": "gift",
        "access_source": "gift",
        "access_until": str(organization.access_until),
        "grace_ends_on": str(organization.access_until + timedelta(14)),
    }
    row = await _audit_row(db, "organization.gift_given", owner)
    assert "Helping us test" in row.summary


async def test_a_year_gift_follows_paid_days(staff: Actor, owner: Actor, db) -> None:
    today = today_nairobi()
    await set_access(db, owner, AccessSource.PAYMENT, today + timedelta(20), 7)

    await _give(staff, owner, "year")

    assert (await organisation(db, owner)).access_until == last_day_of_a_year_from(today + timedelta(21))


async def test_a_forever_gift_restores_a_read_only_account(staff: Actor, owner: Actor, db) -> None:
    await set_access(db, owner, AccessSource.TRIAL, today_nairobi() - timedelta(30))

    await _give(staff, owner)

    organization = await organisation(db, owner)
    assert organization.access_until is None
    assert organization.is_read_only is False


async def test_a_gift_stops_card_charges(staff: Actor, owner: Actor, db) -> None:
    subscription = await _subscribed_org(db, owner)  # the card is due today

    await _give(staff, owner)

    await db.refresh(subscription)
    assert subscription.status == SubscriptionStatus.CANCELLED
    assert subscription.cancelled_at is not None

    # And even a subscription left active would not be charged while gifted.
    subscription.status = SubscriptionStatus.ACTIVE
    await db.commit()
    due = await subscription_service.due_for_renewal(db, date.today())
    assert subscription.id not in {row.id for row in due}


async def test_a_suspended_account_can_be_gifted_and_stays_suspended(staff: Actor, owner: Actor, db) -> None:
    organization = await organisation(db, owner)
    organization.is_active = False
    await db.commit()

    response = await _give(staff, owner)

    assert response.status_code == 200, response.text
    assert (await organisation(db, owner)).is_active is False


# ----------------------------------------------------------------- ending


async def test_ending_a_gift_starts_fourteen_days_of_grace(staff: Actor, owner: Actor, db) -> None:
    await _give(staff, owner)

    response = await _end(staff, owner)

    assert response.status_code == 200, response.text
    organization = await organisation(db, owner)
    assert organization.access_state == AccessState.GRACE
    # Today is the first of the fourteen days.
    assert grace_ends_on(organization.access_until, organization.access_grace_days) == (
        today_nairobi() + timedelta(13)
    )
    row = await _audit_row(db, "organization.gift_ended", owner)
    assert "Asked to stop" in row.summary


async def test_there_is_nothing_to_end(staff: Actor, owner: Actor) -> None:
    on_trial = await _end(staff, owner)
    assert on_trial.status_code == 409
    assert on_trial.json()["detail"] == "This account has no gift to end"

    await _give(staff, owner)
    assert (await _end(staff, owner)).status_code == 200
    assert (await _end(staff, owner)).status_code == 409


# ----------------------------------------------------------------- refusals


async def test_the_staff_organisation_cannot_be_gifted(staff: Actor) -> None:
    response = await _give(staff, staff)

    assert response.status_code == 409
    assert response.json()["detail"] == "The staff organisation does not need a gift"


async def test_only_staff_can_give_a_gift(owner: Actor) -> None:
    assert (await _give(owner, owner)).status_code == 403


async def test_an_unknown_account_and_a_bad_request_are_refused(staff: Actor, owner: Actor) -> None:
    missing = await staff.post(
        f"/api/v1/internal/organizations/{uuid.uuid4()}/gift",
        json={"duration": "forever", "reason": "First adopter"},
    )
    assert missing.status_code == 404
    assert (await _give(staff, owner, "decade")).status_code == 422
    assert (await _give(staff, owner, "year", "ok")).status_code == 422


async def test_a_gifted_account_cannot_open_checkout(staff: Actor, owner: Actor, db, monkeypatch) -> None:
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)

    async def fake_init(**kwargs) -> paystack_service.InitializeResult:
        return paystack_service.InitializeResult(
            reference=f"{paystack_service.SUBSCRIPTION_PREFIX}{kwargs['invoice_id']}",
            authorization_url="https://checkout.paystack.com/abc123",
            access_code="abc123",
        )

    monkeypatch.setattr(paystack_service, "initialize_subscription_charge", fake_init)
    await _give(staff, owner)

    refused = await owner.post("/api/v1/billing/subscription/checkout", json={"plan": "starter"})

    assert refused.status_code == 409
    assert refused.json()["detail"] == "Your account is free of charge right now. There is nothing to pay."

    await _end(staff, owner)
    allowed = await owner.post("/api/v1/billing/subscription/checkout", json={"plan": "starter"})
    assert allowed.status_code == 200, allowed.text
