"""Viewing a customer's account is read-only, enforced on the server."""

import uuid

from httpx import AsyncClient, Response
from sqlalchemy import select

from app.core.security import decode_token
from app.models.audit import AuditLog
from app.models.organization import Organization
from app.models.user import User
from tests.conftest import Actor, fresh_password, make_platform_staff

REASON = "Support call about arrears"
READ_ONLY = "Viewing as a customer is read-only"


async def _start(staff: Actor, target: Actor, body: dict | None = None) -> Response:
    return await staff.post(
        f"/api/v1/internal/users/{target.user['id']}/impersonate",
        json={"reason": REASON} if body is None else body,
    )


async def _view(client: AsyncClient, db, staff: Actor, target: Actor) -> Actor:
    await make_platform_staff(db, staff)
    response = await _start(staff, target)
    assert response.status_code == 200, response.text
    return Actor(client, {"access_token": response.json()["access_token"]}, target.user)


async def _set(db, actor: Actor, **values) -> None:
    user = await db.get(User, uuid.UUID(actor.user["id"]))
    for name, value in values.items():
        setattr(user, name, value)
    await db.commit()


async def test_a_view_can_read_as_the_customer(owner: Actor, other_owner: Actor, client, db) -> None:
    view = await _view(client, db, owner, other_owner)

    me = await view.get("/api/v1/auth/me")
    assert me.status_code == 200, me.text
    assert me.json()["id"] == other_owner.user["id"]
    assert (await view.get("/api/v1/properties")).status_code == 200


async def test_a_view_cannot_change_anything(owner: Actor, other_owner: Actor, client, db) -> None:
    view = await _view(client, db, owner, other_owner)
    sessions = (await other_owner.get("/api/v1/auth/sessions")).json()

    attempts = [
        await view.post("/api/v1/properties", json={"name": "Not mine", "property_type": "residential"}),
        await view.patch("/api/v1/auth/me", json={"full_name": "Someone Else"}),
        await view.delete(f"/api/v1/auth/sessions/{sessions[0]['id']}"),
        await view.post("/api/v1/auth/logout", json={}),
        await view.post(
            "/api/v1/auth/change-password",
            json={"current_password": fresh_password(), "new_password": fresh_password()},
        ),
    ]

    for response in attempts:
        assert response.status_code == 403, response.text
        assert response.json()["detail"] == READ_ONLY
    assert (await other_owner.get("/api/v1/auth/me")).json()["full_name"] == other_owner.user["full_name"]
    assert (await other_owner.get("/api/v1/properties")).json() == []


async def test_a_view_ends_when_the_staff_member_loses_access(
    owner: Actor, other_owner: Actor, client, db
) -> None:
    view = await _view(client, db, owner, other_owner)

    await _set(db, owner, is_platform_staff=False)
    assert (await view.get("/api/v1/auth/me")).status_code == 401

    await _set(db, owner, is_platform_staff=True, is_active=False)
    assert (await view.get("/api/v1/auth/me")).status_code == 401


async def test_a_view_never_reaches_the_admin_area(owner: Actor, other_owner: Actor, client, db) -> None:
    view = await _view(client, db, owner, other_owner)
    # Even if the person being viewed is later made staff.
    await _set(db, other_owner, is_platform_staff=True)

    response = await view.get("/api/v1/internal/users")

    assert response.status_code == 403, response.text


async def test_who_cannot_be_viewed(owner: Actor, other_owner: Actor, db) -> None:
    await make_platform_staff(db, owner)

    await _set(db, other_owner, is_active=False)
    assert (await _start(owner, other_owner)).status_code == 400

    await _set(db, other_owner, is_active=True, is_platform_staff=True)
    assert (await _start(owner, other_owner)).status_code == 403

    await _set(db, other_owner, is_platform_staff=False)
    organization = await db.get(Organization, uuid.UUID(other_owner.user["organization_id"]))
    organization.is_active = False
    await db.commit()
    suspended = await _start(owner, other_owner)
    assert suspended.status_code == 409
    assert "suspended" in suspended.json()["detail"]


async def test_a_reason_is_required_and_recorded(owner: Actor, other_owner: Actor, db) -> None:
    await make_platform_staff(db, owner)

    assert (await _start(owner, other_owner, {})).status_code == 422
    assert (await _start(owner, other_owner, {"reason": "abcd"})).status_code == 422
    assert (await _start(owner, other_owner, {"reason": "x" * 301})).status_code == 422
    assert (await _start(owner, other_owner)).status_code == 200

    row = await db.scalar(
        select(AuditLog).where(
            AuditLog.action == "user.impersonated",
            AuditLog.organization_id == uuid.UUID(other_owner.user["organization_id"]),
        )
    )
    assert REASON in row.summary


async def test_the_view_token_is_short_lived_and_cannot_be_refreshed(
    owner: Actor, other_owner: Actor, db
) -> None:
    await make_platform_staff(db, owner)

    body = (await _start(owner, other_owner)).json()

    claims = decode_token(body["access_token"])
    assert claims["exp"] - claims["iat"] == 1800
    assert "sid" not in claims
    assert "refresh_token" not in body
    organization = await db.get(Organization, uuid.UUID(other_owner.user["organization_id"]))
    assert body["organization_name"] == organization.name


async def test_the_user_list_says_who_is_staff(owner: Actor, other_owner: Actor, db) -> None:
    """The admin screen offers "view as" for customers only, so it has to know."""
    await make_platform_staff(db, owner)

    rows = (await owner.get("/api/v1/internal/users", params={"search": owner.user["email"]})).json()
    assert [row["is_platform_staff"] for row in rows] == [True]

    rows = (await owner.get("/api/v1/internal/users", params={"search": other_owner.user["email"]})).json()
    assert [row["is_platform_staff"] for row in rows] == [False]


async def test_a_view_ends_with_the_staff_session_that_started_it(
    owner: Actor, other_owner: Actor, client, db
) -> None:
    """Signing out everywhere, say after losing a laptop, has to reach the view too."""
    view = await _view(client, db, owner, other_owner)
    assert (await view.get("/api/v1/auth/me")).status_code == 200

    signed_out = await owner.post("/api/v1/auth/logout", json={})
    assert signed_out.status_code == 200, signed_out.text

    ended = await view.get("/api/v1/auth/me")
    assert ended.status_code == 401, ended.text
    assert ended.json()["detail"] == "This view has ended"
