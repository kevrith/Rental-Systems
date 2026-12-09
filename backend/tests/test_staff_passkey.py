"""Platform staff need a passkey as well as a password.

Their account reaches every customer, so a password alone opens nothing under
`/internal`, and once a passkey exists no other second step will do.
"""

import json
import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select

from app.core.config import settings
from app.models.audit import AuditLog
from app.models.session import UserSession
from app.models.user import User
from app.models.webauthn import WebauthnCredential
from app.services import auth_service, otp_service, staff_access_service
from app.services.google_oauth import GoogleIdentity
from tests.conftest import TEST_PASSWORD, Actor
from tests.webauthn_helpers import SoftAuthenticator, assert_passkey, register_passkey

ADMIN = "/api/v1/internal/users"
SETUP = "Register a passkey to use the admin area"
AGAIN = "Sign in with your passkey to use the admin area"
DEVICE = {"X-Device-Id": "staff-laptop"}


async def _make_staff(db, actor: Actor) -> None:
    """The flag only: no passkey, no verified session."""
    user = await db.get(User, uuid.UUID(actor.user["id"]))
    user.is_platform_staff = True
    await db.commit()


async def _access(actor: Actor) -> str | None:
    return (await actor.get("/api/v1/auth/me")).json()["admin_access"]


async def _staff_with_passkey(db, actor: Actor) -> SoftAuthenticator:
    await _make_staff(db, actor)
    key = SoftAuthenticator()
    await register_passkey(actor, key)
    return key


async def _password_step(client: AsyncClient, actor: Actor, **headers) -> dict:
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": actor.user["email"], "password": TEST_PASSWORD},
        headers={**DEVICE, **headers},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def _passkey_step(
    client: AsyncClient, challenge: dict, key: SoftAuthenticator, **assertion
) -> Response:
    options = json.loads(challenge["webauthn_options"])
    credential = key.get(
        challenge_b64url=options["challenge"],
        rp_id=settings.WEBAUTHN_RP_ID,
        origin=settings.WEBAUTHN_ORIGIN,
        **assertion,
    )
    return await client.post(
        "/api/v1/auth/login/verify-webauthn",
        json={"challenge_token": challenge["challenge_token"], "credential": credential},
        headers=DEVICE,
    )


# ---------------------------------------------------------------- admin gate


async def test_staff_without_a_passkey_can_only_set_one_up(owner: Actor, db) -> None:
    await _make_staff(db, owner)

    refused = await owner.get(ADMIN)

    assert refused.status_code == 403
    assert refused.json()["detail"] == SETUP
    assert await _access(owner) == "setup_passkey"


async def test_registering_the_first_passkey_verifies_this_session(owner: Actor, db) -> None:
    await _staff_with_passkey(db, owner)

    assert (await owner.get(ADMIN)).status_code == 200
    assert await _access(owner) == "ready"


async def test_a_session_that_never_used_the_passkey_is_refused(owner: Actor, db) -> None:
    await register_passkey(owner, SoftAuthenticator())  # while still a customer
    await _make_staff(db, owner)

    refused = await owner.get(ADMIN)

    assert refused.status_code == 403
    assert refused.json()["detail"] == AGAIN
    assert await _access(owner) == "sign_in_again"


async def test_revoking_the_session_closes_the_admin_area_at_once(owner: Actor, db) -> None:
    await _staff_with_passkey(db, owner)
    session = await db.scalar(select(UserSession).where(UserSession.user_id == uuid.UUID(owner.user["id"])))
    session.revoked_at = datetime.now(UTC)
    await db.commit()

    assert (await owner.get(ADMIN)).status_code == 403


async def test_customers_have_no_admin_access_state(owner: Actor) -> None:
    assert await _access(owner) is None


# ------------------------------------------------------------------- sign-in


@pytest.mark.parametrize(
    ("require_otp", "delivery"), [(True, "sms"), (True, "manual"), (False, "sms"), (False, "manual")]
)
async def test_nothing_skips_the_passkey(
    owner: Actor, client: AsyncClient, db, monkeypatch: pytest.MonkeyPatch, require_otp, delivery
) -> None:
    key = await _staff_with_passkey(db, owner)
    # Trust this device first, which is what skips the code for everyone else.
    first = await _password_step(client, owner)
    done = await client.post(
        "/api/v1/auth/login/verify-webauthn",
        json={
            "challenge_token": first["challenge_token"],
            "credential": assert_passkey(key, first["webauthn_options"]),
            "remember_device": True,
        },
        headers=DEVICE,
    )
    assert done.status_code == 200, done.text
    monkeypatch.setattr(settings, "REQUIRE_OTP", require_otp)
    monkeypatch.setattr(settings, "OTP_DELIVERY", delivery)

    challenge = await _password_step(client, owner)

    assert challenge["otp_required"] is True
    assert challenge["delivery"] == "passkey"
    assert challenge["tokens"] is None
    assert challenge["webauthn_options"] is not None


async def test_a_code_cannot_finish_a_staff_sign_in(
    owner: Actor, client: AsyncClient, db, fake_redis
) -> None:
    await _staff_with_passkey(db, owner)
    challenge = await _password_step(client, owner)
    purpose, user_id = auth_service.LOGIN_OTP_PURPOSE, owner.user["id"]

    resent = await client.post(
        "/api/v1/auth/login/resend-otp", json={"challenge_token": challenge["challenge_token"]}
    )
    assert resent.status_code == 200, resent.text
    assert await fake_redis.get(f"otp:{purpose}:{user_id}") is None

    # Even a genuine code, made for them some other way.
    code = await otp_service.generate_otp(purpose, user_id)
    response = await client.post(
        "/api/v1/auth/login/verify-otp",
        json={"challenge_token": challenge["challenge_token"], "otp_code": code},
    )
    assert response.status_code == 401, response.text
    assert "access_token" not in response.json()


async def test_google_sign_in_still_needs_the_passkey(
    owner: Actor, client: AsyncClient, db, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = await _staff_with_passkey(db, owner)

    async def fake_verify(credential: str) -> GoogleIdentity:
        return GoogleIdentity(
            sub=f"google-{owner.user['id']}",
            email=owner.user["email"],
            email_verified=True,
            full_name=owner.user["full_name"],
        )

    monkeypatch.setattr(auth_service, "verify_google_credential", fake_verify)

    google = (await client.post("/api/v1/auth/google", json={"credential": "x"}, headers=DEVICE)).json()

    assert google["status"] == "passkey_required"
    assert google["tokens"] is None
    finished = await _passkey_step(client, google, key)
    assert finished.status_code == 200, finished.text


async def test_a_passkey_sign_in_opens_the_admin_area_and_survives_refresh(
    owner: Actor, client: AsyncClient, db
) -> None:
    key = await _staff_with_passkey(db, owner)
    tokens = (await _passkey_step(client, await _password_step(client, owner), key)).json()
    signed_in = Actor(client, tokens, owner.user)
    assert (await signed_in.get(ADMIN)).status_code == 200

    renewed = await client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert renewed.status_code == 200, renewed.text
    assert (await Actor(client, renewed.json(), owner.user).get(ADMIN)).status_code == 200


async def test_staff_must_unlock_the_passkey_with_a_pin_or_biometric(
    owner: Actor, client: AsyncClient, db
) -> None:
    key = await _staff_with_passkey(db, owner)
    challenge = await _password_step(client, owner)

    response = await _passkey_step(client, challenge, key, user_verified=False)

    assert response.status_code == 401, response.text


# ---------------------------------------------------------------- managing keys


async def test_changing_passkeys_needs_a_verified_session(owner: Actor, db) -> None:
    credential_id = await register_passkey(owner, SoftAuthenticator())
    await _make_staff(db, owner)

    options = await owner.post("/api/v1/auth/webauthn/register/options")
    verify = await owner.post("/api/v1/auth/webauthn/register/verify", json={"credential": {}})
    removed = await owner.delete(f"/api/v1/auth/webauthn/credentials/{credential_id}")

    assert [options.status_code, verify.status_code, removed.status_code] == [403, 403, 403]


async def test_the_last_passkey_cannot_be_removed(owner: Actor, db) -> None:
    await _make_staff(db, owner)
    first = await register_passkey(owner, SoftAuthenticator())

    only = await owner.delete(f"/api/v1/auth/webauthn/credentials/{first}")
    assert only.status_code == 409, only.text

    await register_passkey(owner, SoftAuthenticator())
    spare = await owner.delete(f"/api/v1/auth/webauthn/credentials/{first}")
    assert spare.status_code == 200, spare.text

    actions = list(
        await db.scalars(
            select(AuditLog.action).where(
                AuditLog.user_id == uuid.UUID(owner.user["id"]),
                AuditLog.action.like("webauthn.%"),
            )
        )
    )
    assert actions.count("webauthn.credential_registered") == 2
    assert actions.count("webauthn.credential_removed") == 1


async def test_resetting_passkeys_removes_them_and_signs_out(owner: Actor, db) -> None:
    await _staff_with_passkey(db, owner)
    await register_passkey(owner, SoftAuthenticator())
    user = await db.get(User, uuid.UUID(owner.user["id"]))

    removed = await staff_access_service.reset_passkeys(db, user)
    await db.commit()

    assert removed == 2
    assert (
        list(await db.scalars(select(WebauthnCredential).where(WebauthnCredential.user_id == user.id))) == []
    )
    sessions = await db.scalars(select(UserSession).where(UserSession.user_id == user.id))
    assert all(session.revoked_at is not None for session in sessions)


# ----------------------------------------------------- passkey not mandatory


@pytest.fixture
def passkey_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ADMIN_PASSKEY_REQUIRED", False)


async def test_the_passkey_is_required_unless_the_setting_says_otherwise() -> None:
    assert settings.ADMIN_PASSKEY_REQUIRED is True


async def test_staff_without_a_passkey_reach_the_admin_area_when_it_is_optional(
    owner: Actor, db, passkey_optional: None
) -> None:
    await _make_staff(db, owner)

    assert (await owner.get(ADMIN)).status_code == 200
    assert await _access(owner) == "ready"


async def test_a_password_sign_in_is_enough_when_the_passkey_is_optional(
    owner: Actor, client: AsyncClient, db, passkey_optional: None
) -> None:
    await _make_staff(db, owner)

    challenge = await _password_step(client, owner)

    assert challenge["delivery"] != "passkey"
    assert challenge["webauthn_options"] is None


async def test_a_revoked_session_is_still_refused_when_the_passkey_is_optional(
    owner: Actor, db, passkey_optional: None
) -> None:
    await _make_staff(db, owner)
    session = await db.scalar(select(UserSession).where(UserSession.user_id == uuid.UUID(owner.user["id"])))
    session.revoked_at = datetime.now(UTC)
    await db.commit()

    assert (await owner.get(ADMIN)).status_code == 403


async def test_a_passkey_once_registered_is_still_asked_for_when_it_is_optional(
    owner: Actor, client: AsyncClient, db, passkey_optional: None
) -> None:
    key = await _staff_with_passkey(db, owner)

    challenge = await _password_step(client, owner)
    assert challenge["delivery"] == "passkey"

    done = await _passkey_step(client, challenge, key)
    assert done.status_code == 200, done.text


async def test_the_last_passkey_can_be_removed_when_it_is_optional(
    owner: Actor, db, passkey_optional: None
) -> None:
    await _make_staff(db, owner)
    only = await register_passkey(owner, SoftAuthenticator())

    removed = await owner.delete(f"/api/v1/auth/webauthn/credentials/{only}")

    assert removed.status_code == 200, removed.text
    assert (await owner.get(ADMIN)).status_code == 200
    assert await _access(owner) == "ready"
