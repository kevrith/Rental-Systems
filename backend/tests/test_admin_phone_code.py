"""Platform staff prove an owner's phone number with a code handed over by hand.

RentFlow texts nothing while `OTP_DELIVERY=manual`, so staff make a one-time
code on the owner's account, send it from their own phone, and the owner types
it in. That is the same check the texted flow uses, just delivered by a person.
"""

import json
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditLog
from app.models.user import User
from tests.conftest import Actor, make_platform_staff

pytestmark = pytest.mark.usefixtures("manual_otp_delivery")


async def _staff(db: AsyncSession, actor: Actor) -> Actor:
    await make_platform_staff(db, actor)
    return actor


async def _set_verified(db: AsyncSession, actor: Actor, value: bool) -> None:
    user = await db.get(User, uuid.UUID(actor.user["id"]))
    user.is_phone_verified = value
    await db.commit()


def _url(actor: Actor) -> str:
    return f"/api/v1/internal/users/{actor.user['id']}/phone-code"


async def test_staff_make_a_code_the_owner_enters_to_verify_their_phone(
    owner: Actor, other_owner: Actor, db: AsyncSession
) -> None:
    staff = await _staff(db, owner)
    await _set_verified(db, other_owner, False)

    response = await staff.post(_url(other_owner))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["code"].isdigit()
    assert body["code"] in body["message"]
    assert body["recipient_name"] == other_owner.user["full_name"]
    assert body["phone_number"].lstrip("+").isdigit()
    assert body["expires_in_seconds"] > 0

    verified = await other_owner.post("/api/v1/auth/verify-phone", json={"otp_code": body["code"]})
    assert verified.status_code == 200, verified.text
    assert verified.json()["is_phone_verified"] is True


async def test_a_wrong_code_does_not_verify_the_phone(
    owner: Actor, other_owner: Actor, db: AsyncSession
) -> None:
    staff = await _staff(db, owner)
    await _set_verified(db, other_owner, False)
    code = (await staff.post(_url(other_owner))).json()["code"]
    wrong = "000000" if code != "000000" else "111111"

    response = await other_owner.post("/api/v1/auth/verify-phone", json={"otp_code": wrong})

    assert response.status_code == 400
    me = await other_owner.get("/api/v1/auth/me")
    assert me.json()["is_phone_verified"] is False


async def test_a_second_code_cancels_the_first(owner: Actor, other_owner: Actor, db: AsyncSession) -> None:
    staff = await _staff(db, owner)
    await _set_verified(db, other_owner, False)
    first = (await staff.post(_url(other_owner))).json()["code"]
    second = (await staff.post(_url(other_owner))).json()["code"]
    if first == second:
        pytest.skip("two random codes collided")

    response = await other_owner.post("/api/v1/auth/verify-phone", json={"otp_code": first})

    assert response.status_code == 400


async def test_a_phone_that_is_already_verified_gets_no_code(
    owner: Actor, other_owner: Actor, db: AsyncSession
) -> None:
    staff = await _staff(db, owner)
    await _set_verified(db, other_owner, True)

    response = await staff.post(_url(other_owner))

    assert response.status_code == 409
    assert "already verified" in response.json()["detail"].lower()


async def test_staff_cannot_make_a_code_for_their_own_account(owner: Actor, db: AsyncSession) -> None:
    staff = await _staff(db, owner)
    await _set_verified(db, staff, False)

    response = await staff.post(_url(staff))

    assert response.status_code == 409


async def test_an_unknown_user_is_not_found(owner: Actor, db: AsyncSession) -> None:
    staff = await _staff(db, owner)

    response = await staff.post(f"/api/v1/internal/users/{uuid.uuid4()}/phone-code")

    assert response.status_code == 404


async def test_a_customer_cannot_make_a_phone_code(owner: Actor, other_owner: Actor) -> None:
    response = await owner.post(_url(other_owner))

    assert response.status_code == 403


async def test_the_audit_entry_names_who_and_never_the_code(
    owner: Actor, other_owner: Actor, db: AsyncSession
) -> None:
    staff = await _staff(db, owner)
    await _set_verified(db, other_owner, False)

    code = (await staff.post(_url(other_owner))).json()["code"]

    rows = list(
        await db.scalars(
            select(AuditLog).where(
                AuditLog.action == "user.phone_code_issued",
                AuditLog.user_id == uuid.UUID(staff.user["id"]),
                AuditLog.organization_id == uuid.UUID(other_owner.user["organization_id"]),
            )
        )
    )
    assert len(rows) == 1
    assert code not in json.dumps([rows[0].summary, rows[0].changes])


async def test_the_organisation_list_says_whether_the_owner_phone_is_verified(
    owner: Actor, other_owner: Actor, db: AsyncSession
) -> None:
    staff = await _staff(db, owner)
    await _set_verified(db, other_owner, False)

    def row_of(rows: list[dict]) -> dict:
        return next(r for r in rows if r["id"] == other_owner.user["organization_id"])

    first = row_of((await staff.get("/api/v1/internal/organizations/detail")).json())
    assert first["owner_id"] == other_owner.user["id"]
    assert first["owner_phone_verified"] is False

    await _set_verified(db, other_owner, True)
    second = row_of((await staff.get("/api/v1/internal/organizations/detail")).json())
    assert second["owner_phone_verified"] is True
