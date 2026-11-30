"""A passkey can only finish the sign-in of the account it was registered to."""

from httpx import AsyncClient

from tests.conftest import TEST_PASSWORD, Actor
from tests.webauthn_helpers import SoftAuthenticator, assert_passkey, register_passkey


async def test_another_accounts_passkey_cannot_finish_a_login(
    owner: Actor, other_owner: Actor, client: AsyncClient
) -> None:
    own_key, outsider_key = SoftAuthenticator(), SoftAuthenticator()
    await register_passkey(owner, own_key)
    await register_passkey(other_owner, outsider_key)
    challenge = (
        await client.post(
            "/api/v1/auth/login", json={"email": owner.user["email"], "password": TEST_PASSWORD}
        )
    ).json()

    response = await client.post(
        "/api/v1/auth/login/verify-webauthn",
        json={
            "challenge_token": challenge["challenge_token"],
            "credential": assert_passkey(outsider_key, challenge["webauthn_options"]),
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Passkey not recognised"
