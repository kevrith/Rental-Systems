"""The paid-until date decides who can add and change data.

Reading is never affected: a read-only account keeps every record visible.
"""

from datetime import timedelta

import pytest

from app.core.access import AccessSource, today_nairobi
from app.models.organization import SubscriptionPlan
from app.models.subscription import SubscriptionStatus
from app.services import paystack_service, subscription_service
from app.services.file_service import GIGABYTE, effective_storage_limit_bytes
from app.tasks import scheduled
from tests.access_helpers import organisation, set_access
from tests.conftest import Actor
from tests.test_subscription_billing import _subscribed_org

PROPERTY = {"name": "Gate Court", "address": "1 Gate Road", "property_type": "residential"}


@pytest.mark.parametrize(
    ("source", "days_ago", "grace", "status", "words"),
    [
        (AccessSource.TRIAL, 0, 0, 201, None),
        (AccessSource.TRIAL, 1, 0, 402, "free trial has ended"),
        (AccessSource.GIFT, 14, 14, 201, None),
        (AccessSource.GIFT, 15, 14, 402, "free access has ended"),
        (AccessSource.PAYMENT, 7, 7, 201, None),
        (AccessSource.PAYMENT, 8, 7, 402, "unpaid"),
        (AccessSource.PAYMENT, 1, 0, 402, "subscription has ended"),
    ],
)
async def test_creating_a_property(owner: Actor, db, source, days_ago, grace, status, words) -> None:
    await set_access(db, owner, source, today_nairobi() - timedelta(days_ago), grace)

    write = await owner.post("/api/v1/properties", json=PROPERTY)

    assert write.status_code == status, write.text
    if words:
        assert words in write.json()["detail"]
    assert (await owner.get("/api/v1/properties")).status_code == 200


async def test_three_failed_renewals_stop_the_retries_but_not_writing_before_grace_ends(
    owner: Actor, db, monkeypatch
) -> None:
    subscription = await _subscribed_org(db, owner)

    async def declined(**kwargs):
        raise paystack_service.PaystackError("Declined")

    monkeypatch.setattr(paystack_service, "charge_authorization", declined)

    for _ in range(subscription_service.MAX_ATTEMPTS):
        await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
        await db.commit()

    assert subscription.status == SubscriptionStatus.LAPSED
    assert (await organisation(db, owner)).is_read_only is False

    organization = await set_access(db, owner, AccessSource.PAYMENT, today_nairobi() - timedelta(8), 7)
    assert organization.is_read_only is True


async def test_the_organisation_reports_its_state(owner: Actor, db) -> None:
    body = (await owner.get("/api/v1/organizations/me")).json()

    assert body["access_state"] == "trial"
    assert body["access_source"] == "trial"
    assert body["grace_ends_on"] is None
    assert 29 <= body["trial_days_remaining"] <= 30

    await set_access(db, owner, AccessSource.PAYMENT, today_nairobi() - timedelta(2), 7)
    body = (await owner.get("/api/v1/organizations/me")).json()

    assert body["access_state"] == "grace"
    assert body["grace_ends_on"] == str(today_nairobi() + timedelta(5))
    assert (body["is_trial"], body["is_read_only"]) == (False, False)


async def test_a_gift_has_the_business_storage_allowance(owner: Actor, db) -> None:
    organization = await organisation(db, owner)
    assert effective_storage_limit_bytes(organization) == 5 * GIGABYTE

    organization = await set_access(db, owner, AccessSource.GIFT, None, 14)

    assert effective_storage_limit_bytes(organization) == 100 * GIGABYTE

    # Never less than the plan already gives: Enterprise stays unlimited.
    organization.subscription_plan = SubscriptionPlan.ENTERPRISE
    assert effective_storage_limit_bytes(organization) is None


async def test_extra_gb_adds_to_the_plan_limit(owner: Actor, db) -> None:
    organization = await organisation(db, owner)

    assert effective_storage_limit_bytes(organization, extra_gb=50) == 55 * GIGABYTE


async def test_extra_gb_adds_to_a_staff_set_override(owner: Actor, db) -> None:
    organization = await organisation(db, owner)
    organization.storage_limit_bytes = 2 * GIGABYTE

    assert effective_storage_limit_bytes(organization, extra_gb=50) == 52 * GIGABYTE


async def test_unlimited_stays_unlimited_with_extra_gb(owner: Actor, db) -> None:
    organization = await organisation(db, owner)
    organization.subscription_plan = SubscriptionPlan.ENTERPRISE

    assert effective_storage_limit_bytes(organization, extra_gb=50) is None


async def _reminded_organisations(db, monkeypatch) -> list:
    """Run the trial reminder task's body, recording who it would message."""
    reminded: list = []

    async def record(*args, **kwargs):
        reminded.append(kwargs["organization_id"])

    monkeypatch.setattr(scheduled.notification_service, "send", record)
    captured: list = []
    monkeypatch.setattr(scheduled, "run_async", lambda work: captured.append(work) or 0)
    scheduled.send_trial_reminders.run.__wrapped__()
    await captured[0](db)
    return reminded


async def test_only_trials_are_reminded_that_the_trial_is_ending(owner: Actor, db, monkeypatch) -> None:
    organization = await set_access(db, owner, AccessSource.GIFT, today_nairobi() + timedelta(7), 14)
    assert organization.id not in await _reminded_organisations(db, monkeypatch)

    await set_access(db, owner, AccessSource.TRIAL, today_nairobi() + timedelta(7))
    assert organization.id in await _reminded_organisations(db, monkeypatch)
