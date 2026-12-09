"""Recording, listing and voiding direct payments from the admin area."""

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.access import AccessSource, today_nairobi
from app.models.audit import AuditLog
from app.models.subscription import SubscriptionInvoice
from tests.access_helpers import set_access
from tests.billing_helpers import saved_card_org
from tests.conftest import Actor, make_platform_staff

T = today_nairobi()


@pytest.fixture
async def staff(db, other_owner: Actor) -> Actor:
    await make_platform_staff(db, other_owner)
    return other_owner


def _url(owner: Actor, suffix: str = "") -> str:
    return f"/api/v1/internal/organizations/{owner.user['organization_id']}/subscription-payments{suffix}"


def _body(**changes) -> dict:
    body = {
        "plan": "starter",
        "interval": "monthly",
        "months": 3,
        "amount": "6000.00",
        "method": "mpesa",
        "reference": f"QK{uuid.uuid4().hex[:8].upper()}",
        "received_on": str(T),
    }
    body.update(changes)
    return body


async def _audit(db, action: str, owner: Actor) -> list[AuditLog]:
    return list(
        await db.scalars(
            select(AuditLog).where(
                AuditLog.action == action,
                AuditLog.organization_id == uuid.UUID(owner.user["organization_id"]),
            )
        )
    )


async def test_preview_says_the_date_and_writes_nothing(staff: Actor, owner: Actor, db) -> None:
    await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))

    response = await staff.post(_url(owner, "/preview"), json=_body())

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["period_start"] == str(T + timedelta(11))
    assert data["access_until"] == data["period_end"]
    assert data["grace_ends_on"] == str(date.fromisoformat(data["period_end"]) + timedelta(7))
    rows = list(
        await db.scalars(
            select(SubscriptionInvoice).where(
                SubscriptionInvoice.organization_id == uuid.UUID(owner.user["organization_id"])
            )
        )
    )
    assert rows == []
    assert await _audit(db, "subscription.payment_recorded", owner) == []


async def test_record_then_list_then_void(staff: Actor, owner: Actor, db) -> None:
    await set_access(db, owner, AccessSource.TRIAL, T + timedelta(10))
    body = _body()

    recorded = await staff.post(_url(owner), json=body)

    assert recorded.status_code == 201, recorded.text
    payment = recorded.json()
    assert payment["source"] == "direct"
    assert payment["method"] == "mpesa"
    assert payment["external_reference"] == body["reference"]
    assert payment["amount"] == "6000.00"
    assert payment["plan"] == "starter"
    assert payment["status"] == "paid"
    assert payment["period_start"] == str(T + timedelta(11))
    assert payment["received_on"] == str(T)
    assert payment["recorded_by_name"] == staff.user["full_name"]
    assert payment["can_void"] is True

    listed = await staff.get(_url(owner))
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [payment["id"]]
    assert listed.json()[0]["can_void"] is True

    entry = (await _audit(db, "subscription.payment_recorded", owner))[0]
    assert "6000.00" in entry.summary
    assert body["reference"] in entry.summary

    voided = await staff.post(_url(owner, f"/{payment['id']}/void"), json={"reason": "Wrong customer"})

    assert voided.status_code == 200, voided.text
    assert voided.json()["access_source"] == "trial"
    after = (await staff.get(_url(owner))).json()
    assert after[0]["status"] == "void"
    assert after[0]["void_reason"] == "Wrong customer"
    assert after[0]["can_void"] is False
    assert len(await _audit(db, "subscription.payment_voided", owner)) == 1


async def test_only_the_latest_direct_payment_can_be_voided(staff: Actor, owner: Actor) -> None:
    first = (await staff.post(_url(owner), json=_body())).json()
    second = (await staff.post(_url(owner), json=_body())).json()

    listed = (await staff.get(_url(owner))).json()

    assert [row["id"] for row in listed] == [second["id"], first["id"]]  # newest first
    assert [row["can_void"] for row in listed] == [True, False]
    refused = await staff.post(_url(owner, f"/{first['id']}/void"), json={"reason": "Wrong customer"})
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Void the newer payment first"


async def test_a_paystack_payment_is_listed_but_cannot_be_voided(staff: Actor, owner: Actor, db) -> None:
    subscription = await saved_card_org(db, owner)
    paid = await db.scalar(
        select(SubscriptionInvoice).where(SubscriptionInvoice.subscription_id == subscription.id)
    )
    assert paid is not None
    paid.paid_at = datetime.now(UTC)
    await db.commit()

    listed = (await staff.get(_url(owner))).json()

    assert len(listed) == 1
    assert listed[0]["source"] == "paystack"
    assert listed[0]["can_void"] is False
    assert listed[0]["recorded_by_name"] is None
    assert listed[0]["plan"] == "starter"
    assert listed[0]["received_on"] is not None


async def test_refusals_are_explained(staff: Actor, owner: Actor, db) -> None:
    await set_access(db, owner, AccessSource.GIFT, None, 14)

    gifted = await staff.post(_url(owner), json=_body())
    assert gifted.status_code == 409
    assert "End the gift" in gifted.json()["detail"]
    assert (await staff.post(_url(owner, "/preview"), json=_body())).status_code == 409

    await set_access(db, owner, AccessSource.TRIAL, T + timedelta(5))
    first = _body()
    assert (await staff.post(_url(owner), json=first)).status_code == 201
    again = await staff.post(_url(owner), json=first)
    assert again.status_code == 409
    assert again.json()["detail"] == "That reference has already been recorded"


@pytest.mark.parametrize(
    "change",
    [
        {"amount": "0"},
        {"amount": "abc"},
        {"months": 0},
        {"months": 13},
        {"method": "cheque"},
        {"plan": "gold"},
        {"interval": "weekly"},
        {"received_on": "yesterday"},
    ],
)
async def test_a_bad_body_is_rejected(change, staff: Actor, owner: Actor) -> None:
    for suffix in ("", "/preview"):
        response = await staff.post(_url(owner, suffix), json=_body(**change))
        assert response.status_code == 422, (suffix, response.text)


async def test_a_future_date_and_a_missing_reference_say_what_is_wrong(staff: Actor, owner: Actor) -> None:
    future = await staff.post(_url(owner), json=_body(received_on=str(T + timedelta(1))))
    assert future.status_code == 422
    assert future.json()["detail"] == "The payment cannot be dated in the future"

    missing = await staff.post(_url(owner), json=_body(reference=None))
    assert missing.status_code == 422
    assert missing.json()["detail"] == "Enter the M-PESA code or bank reference"


async def test_only_staff_can_use_them(owner: Actor, other_owner: Actor) -> None:
    for actor in (owner, other_owner):
        target = _url(owner)
        assert (await actor.post(target, json=_body())).status_code == 403
        assert (await actor.post(f"{target}/preview", json=_body())).status_code == 403
        assert (await actor.get(target)).status_code == 403
        assert (
            await actor.post(f"{target}/{uuid.uuid4()}/void", json={"reason": "No reason"})
        ).status_code == 403


async def test_an_unknown_organisation_or_payment_is_not_found(staff: Actor, owner: Actor) -> None:
    nowhere = f"/api/v1/internal/organizations/{uuid.uuid4()}/subscription-payments"
    assert (await staff.post(nowhere, json=_body())).status_code == 404
    assert (await staff.post(f"{nowhere}/preview", json=_body())).status_code == 404
    assert (await staff.get(nowhere)).status_code == 404

    missing = await staff.post(_url(owner, f"/{uuid.uuid4()}/void"), json={"reason": "No such payment"})
    assert missing.status_code == 404


async def test_a_void_needs_a_real_reason(staff: Actor, owner: Actor) -> None:
    payment = (await staff.post(_url(owner), json=_body())).json()

    for reason in ("", "no", "x" * 301):
        response = await staff.post(_url(owner, f"/{payment['id']}/void"), json={"reason": reason})
        assert response.status_code == 422
