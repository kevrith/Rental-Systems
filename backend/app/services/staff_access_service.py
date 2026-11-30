"""What platform staff need before the admin area opens to them.

A staff account reaches every customer, so a password is not enough: it needs a
registered passkey, and the session in use has to have been proved with it.
Nothing here applies to customers.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.session import UserSession
from app.models.user import User
from app.models.webauthn import WebauthnCredential
from app.services import session_service

AdminAccess = Literal["ready", "setup_passkey", "sign_in_again"]

REFUSALS: dict[AdminAccess, str] = {
    "setup_passkey": "Register a passkey to use the admin area",
    "sign_in_again": "Sign in with your passkey to use the admin area",
}


async def passkey_count(db: AsyncSession, user: User) -> int:
    total = await db.scalar(
        select(func.count(WebauthnCredential.id)).where(WebauthnCredential.user_id == user.id)
    )
    return total or 0


async def requires_passkey(db: AsyncSession, user: User) -> bool:
    """True when only a passkey may finish this person's sign-in."""
    return user.is_platform_staff and await passkey_count(db, user) > 0


async def is_session_verified(db: AsyncSession, user: User, session_id: uuid.UUID | None) -> bool:
    """Whether this is a live session of `user` that was proved with a passkey.

    Read from the row rather than the token, so revoking a session closes the
    admin area at once instead of when the access token expires.
    """
    if session_id is None:
        return False
    session = await db.get(UserSession, session_id)
    return (
        session is not None
        and session.user_id == user.id
        and session.revoked_at is None
        and session.expires_at > datetime.now(UTC)
        and session.passkey_verified_at is not None
    )


async def admin_access(db: AsyncSession, user: User, session_id: uuid.UUID | None) -> AdminAccess | None:
    """Where this person stands with the admin area; `None` if they are not staff."""
    if not user.is_platform_staff:
        return None
    if await passkey_count(db, user) == 0:
        return "setup_passkey"
    return "ready" if await is_session_verified(db, user, session_id) else "sign_in_again"


async def mark_session_verified(db: AsyncSession, session_id: uuid.UUID | None) -> None:
    session = await db.get(UserSession, session_id) if session_id else None
    if session is not None:
        session.passkey_verified_at = datetime.now(UTC)


async def reset_passkeys(db: AsyncSession, user: User) -> int:
    """Remove every passkey and sign out everywhere. Does not commit.

    The way back for someone who has lost all their passkeys. Only
    `scripts/create_superadmin.py` calls it, which needs database access.
    """
    credentials = list(
        await db.scalars(select(WebauthnCredential).where(WebauthnCredential.user_id == user.id))
    )
    for credential in credentials:
        await db.delete(credential)
    await session_service.revoke_all(db, user.id)
    return len(credentials)
