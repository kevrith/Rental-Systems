"""A software WebAuthn authenticator and the ceremonies tests drive with it.

It builds a genuine COSE public key, a spec-shaped `authenticatorData`
structure and a real ECDSA signature, so tests prove the cryptographic round
trip works rather than that the verification layer was called.
"""

import base64
import hashlib
import json
import secrets

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.config import settings
from tests.conftest import Actor

# The "user verified" bit: the authenticator was unlocked by PIN or biometric.
UV = 0b00000100


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class SoftAuthenticator:
    """A minimal WebAuthn authenticator: one ES256 keypair, attestation format
    "none". Enough to drive a real registration and authentication ceremony
    against `webauthn_service` without a browser."""

    def __init__(self) -> None:
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = secrets.token_bytes(32)
        self.sign_count = 0

    def _cose_public_key(self) -> bytes:
        numbers = self.private_key.public_key().public_numbers()
        return cbor2.dumps(
            {
                1: 2,  # kty: EC2
                3: -7,  # alg: ES256
                -1: 1,  # crv: P-256
                -2: numbers.x.to_bytes(32, "big"),
                -3: numbers.y.to_bytes(32, "big"),
            }
        )

    def create(self, *, challenge_b64url: str, rp_id: str, origin: str, user_verified: bool = True) -> dict:
        client_data = json.dumps(
            {"type": "webauthn.create", "challenge": challenge_b64url, "origin": origin}
        ).encode()
        rp_id_hash = hashlib.sha256(rp_id.encode()).digest()
        flags = 0b01000001 | (UV if user_verified else 0)  # UP + AT
        auth_data = (
            rp_id_hash
            + bytes([flags])
            + self.sign_count.to_bytes(4, "big")
            + b"\x00" * 16  # aaguid
            + len(self.credential_id).to_bytes(2, "big")
            + self.credential_id
            + self._cose_public_key()
        )
        attestation_object = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": auth_data})
        return {
            "id": _b64url(self.credential_id),
            "rawId": _b64url(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": _b64url(client_data),
                "attestationObject": _b64url(attestation_object),
            },
        }

    def get(self, *, challenge_b64url: str, rp_id: str, origin: str, user_verified: bool = True) -> dict:
        self.sign_count += 1
        client_data = json.dumps(
            {"type": "webauthn.get", "challenge": challenge_b64url, "origin": origin}
        ).encode()
        rp_id_hash = hashlib.sha256(rp_id.encode()).digest()
        auth_data = (
            rp_id_hash
            + bytes([0b00000001 | (UV if user_verified else 0)])
            + self.sign_count.to_bytes(4, "big")
        )
        client_data_hash = hashlib.sha256(client_data).digest()
        signature = self.private_key.sign(auth_data + client_data_hash, ec.ECDSA(hashes.SHA256()))
        return {
            "id": _b64url(self.credential_id),
            "rawId": _b64url(self.credential_id),
            "type": "public-key",
            "response": {
                "clientDataJSON": _b64url(client_data),
                "authenticatorData": _b64url(auth_data),
                "signature": _b64url(signature),
                "userHandle": None,
            },
        }


async def register_passkey(actor: Actor, authenticator: SoftAuthenticator) -> str:
    """Run the registration ceremony for `actor` and return the credential row id."""
    response = await actor.post("/api/v1/auth/webauthn/register/options")
    assert response.status_code == 200, response.text
    options = json.loads(response.json()["options"])
    credential = authenticator.create(
        challenge_b64url=options["challenge"],
        rp_id=settings.WEBAUTHN_RP_ID,
        origin=settings.WEBAUTHN_ORIGIN,
    )
    verified = await actor.post(
        "/api/v1/auth/webauthn/register/verify",
        json={"credential": credential, "device_name": "Test phone"},
    )
    assert verified.status_code == 200, verified.text
    return verified.json()["id"]


def assert_passkey(authenticator: SoftAuthenticator, options_json: str) -> dict:
    """Sign the challenge in a login's `webauthn_options`."""
    options = json.loads(options_json)
    return authenticator.get(
        challenge_b64url=options["challenge"],
        rp_id=settings.WEBAUTHN_RP_ID,
        origin=settings.WEBAUTHN_ORIGIN,
    )
