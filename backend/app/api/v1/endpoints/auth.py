import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.permissions import permissions_for
from app.core.security import decode_token
from app.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    ForgotPasswordRequest,
    GoogleAuthRequest,
    GoogleAuthResponse,
    GoogleRegisterRequest,
    LoginChallengeResponse,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    PinEnrollRequest,
    PinLoginRequest,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    ResendEmailVerificationRequest,
    ResendLoginOtpRequest,
    ResetPasswordRequest,
    SessionRead,
    TokenResponse,
    VerifyEmailRequest,
    VerifyLoginOtpRequest,
    VerifyLoginWebauthnRequest,
    VerifyPhoneRequest,
    WebauthnCredentialRead,
    WebauthnRegistrationVerify,
)
from app.schemas.handover import AuthConfig
from app.schemas.user import UpdateProfileRequest, UserProfile, UserRead
from app.services import (
    auth_service,
    session_service,
    staff_access_service,
    user_service,
    webauthn_service,
)

router = APIRouter()


@router.get("/config", response_model=AuthConfig)
async def auth_config() -> AuthConfig:
    """How sign-in codes reach people, so the screens say the right thing.

    Public and carries no secret: it only tells the login page whether to say
    "check your SMS" or "ask your landlord or caretaker".
    """
    return AuthConfig(otp_delivery=settings.OTP_DELIVERY)


@router.post("/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> RegisterResponse:
    organization, user, tokens = await auth_service.register_organization(db, payload, request)
    return RegisterResponse(organization=organization, user=user, tokens=tokens)  # type: ignore[arg-type]


@router.post("/login", response_model=LoginChallengeResponse)
async def login(
    payload: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> LoginChallengeResponse:
    """Step 1: verify the password. Trusted devices get tokens here; everyone else
    gets an OTP challenge."""
    return await auth_service.initiate_login(db, payload, request)


@router.post("/google", response_model=GoogleAuthResponse)
async def google_auth(
    payload: GoogleAuthRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> GoogleAuthResponse:
    """Sign in with Google. Recognized accounts get tokens immediately — no OTP
    step. An unrecognized Google account comes back as `needs_registration` so
    the frontend can collect the org/account details Google doesn't supply."""
    return await auth_service.authenticate_with_google(db, payload.credential, request)


@router.post("/google/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED)
async def google_register(
    payload: GoogleRegisterRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> RegisterResponse:
    """Create a new organization + account from a Google identity plus the
    org/account-type/phone details `/auth/google` couldn't get from Google."""
    organization, user, tokens = await auth_service.register_organization_with_google(db, payload, request)
    return RegisterResponse(organization=organization, user=user, tokens=tokens)  # type: ignore[arg-type]


@router.post("/login/resend-otp", response_model=MessageResponse)
async def resend_login_otp(
    payload: ResendLoginOtpRequest, db: AsyncSession = Depends(get_db)
) -> MessageResponse:
    """Send a fresh login code without starting over — the password was already
    checked to get this challenge token."""
    return await auth_service.resend_login_otp(db, payload.challenge_token)


@router.post("/login/verify-otp", response_model=TokenResponse)
async def verify_login_otp(
    payload: VerifyLoginOtpRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    """Step 2: verify the OTP and open a session."""
    return await auth_service.complete_login(
        db, payload.challenge_token, payload.otp_code, payload.remember_device, request
    )


# Both PIN routes sit under /auth/login on purpose: that prefix is already
# public (there is no session yet) and already on the strict rate-limit list.
@router.post("/login/pin", response_model=TokenResponse)
async def login_with_pin(
    payload: PinLoginRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    """Caretaker sign-in with phone number and PIN, from their registered phone."""
    return await auth_service.pin_login(db, payload, request)


@router.post("/login/pin/enroll", response_model=TokenResponse)
async def enroll_pin(
    payload: PinEnrollRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    """Choose a PIN on this phone using a code the landlord handed over."""
    return await auth_service.pin_enroll(db, payload, request)


@router.post("/login/verify-webauthn", response_model=TokenResponse)
async def verify_login_webauthn(
    payload: VerifyLoginWebauthnRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    """Step 2, biometric path: verify a passkey assertion instead of an OTP."""
    return await auth_service.complete_login_with_webauthn(
        db, payload.challenge_token, payload.credential, payload.remember_device, request
    )


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    payload: RefreshRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> TokenResponse:
    return await session_service.rotate(db, payload.refresh_token, request)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    payload: LogoutRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """End the session the caller is on. Falls back to the refresh token's session
    when the access token predates session binding."""
    session_id: uuid.UUID | None = None
    if payload.refresh_token:
        token_payload = decode_token(payload.refresh_token)
        if token_payload and token_payload.get("sid"):
            session_id = uuid.UUID(token_payload["sid"])

    if session_id:
        await session_service.revoke(db, current_user, session_id)
    else:
        await session_service.revoke_all(db, current_user.id)
    await db.commit()
    return MessageResponse(message="Signed out")


# ----------------------------------------------------------------- verification


@router.post("/verify-phone", response_model=UserRead)
async def verify_phone(
    payload: VerifyPhoneRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    return await auth_service.verify_phone(db, current_user, payload.otp_code)


@router.post("/verify-phone/resend", status_code=status.HTTP_204_NO_CONTENT)
async def resend_phone_verification(current_user: User = Depends(get_current_user)) -> None:
    await auth_service.resend_phone_verification(current_user)


@router.post("/verify-email", response_model=UserRead)
async def verify_email(payload: VerifyEmailRequest, db: AsyncSession = Depends(get_db)) -> User:
    return await auth_service.verify_email(db, payload.token)


@router.post("/verify-email/resend", response_model=MessageResponse)
async def resend_email_verification(
    payload: ResendEmailVerificationRequest, db: AsyncSession = Depends(get_db)
) -> MessageResponse:
    await auth_service.resend_email_verification(db, payload.email)
    return MessageResponse(message="If that address needs verifying, a new link is on its way.")


# -------------------------------------------------------------------- passwords


@router.post("/forgot-password", response_model=MessageResponse)
async def forgot_password(
    payload: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)
) -> MessageResponse:
    await auth_service.request_password_reset(db, payload.email)
    return MessageResponse(message="If that account exists, a reset link is on its way.")


@router.post("/reset-password", response_model=MessageResponse)
async def reset_password(
    payload: ResetPasswordRequest, db: AsyncSession = Depends(get_db)
) -> MessageResponse:
    await auth_service.reset_password(db, payload.token, payload.new_password)
    return MessageResponse(message="Password updated. Please log in again.")


@router.post("/change-password", response_model=MessageResponse)
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await user_service.change_password(
        db, current_user, payload.current_password, payload.new_password, request
    )
    return MessageResponse(message="Password changed. Other devices have been signed out.")


# ---------------------------------------------------------------------- profile


async def _profile(db: AsyncSession, request: Request, user: User) -> UserProfile:
    return UserProfile(
        **UserRead.model_validate(user).model_dump(),
        permissions=permissions_for(user.role),
        admin_access=await staff_access_service.admin_access(db, user, _current_session_id(request)),
    )


@router.get("/me", response_model=UserProfile)
async def me(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    return await _profile(db, request, current_user)


@router.patch("/me", response_model=UserProfile)
async def update_me(
    payload: UpdateProfileRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    user = await user_service.update_profile(db, current_user, payload, request)
    return await _profile(db, request, user)


@router.post("/me/data-export")
async def export_own_data(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Self-service data export (Sprint 25, US-106). Erasure already has a
    working path at `/me/delete` (US-004)."""
    download_url = await user_service.export_own_data(db, current_user, request)
    return {"download_url": download_url}


@router.post("/me/delete", response_model=MessageResponse)
async def request_account_deletion(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    grace_days = await user_service.request_account_deletion(db, current_user, request)
    return MessageResponse(
        message=(
            f"Deletion requested. Your account stays recoverable for {grace_days} days — "
            "log in and cancel any time before then."
        )
    )


@router.post("/me/delete/cancel", response_model=MessageResponse)
async def cancel_account_deletion(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await user_service.cancel_account_deletion(db, current_user, request)
    return MessageResponse(message="Deletion cancelled. Your account is active again.")


# ------------------------------------------------------------------ saved signature


class SaveSignatureRequest(BaseModel):
    signature: str  # base64 PNG data URL, e.g. "data:image/png;base64,..."


@router.get("/me/signature")
async def get_my_signature(
    current_user: User = Depends(get_current_user),
) -> dict:
    """Return the caller's saved signature, or null if none has been set."""
    return {"signature": current_user.saved_signature}


@router.put("/me/signature", response_model=UserProfile)
async def save_my_signature(
    body: SaveSignatureRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    """Save (or replace) the caller's reusable signature."""
    if not body.signature.startswith("data:image/"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Signature must be a valid image data URL",
        )
    current_user.saved_signature = body.signature
    await db.commit()
    await db.refresh(current_user)
    return await _profile(db, request, current_user)


@router.delete("/me/signature", response_model=MessageResponse)
async def delete_my_signature(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Remove the caller's saved signature."""
    current_user.saved_signature = None
    await db.commit()
    return MessageResponse(message="Signature removed.")


# --------------------------------------------------------------------- sessions


@router.get("/sessions", response_model=list[SessionRead])
async def list_sessions(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SessionRead]:
    current_session_id = _current_session_id(request)
    sessions = await session_service.list_sessions(db, current_user)
    return [
        SessionRead(
            **SessionRead.model_validate(session).model_dump(exclude={"is_current"}),
            is_current=session.id == current_session_id,
        )
        for session in sessions
    ]


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
async def revoke_session(
    session_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await session_service.revoke(db, current_user, session_id)
    await db.commit()
    return MessageResponse(message="Session revoked")


@router.post("/sessions/revoke-others", response_model=MessageResponse)
async def revoke_other_sessions(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    revoked = await session_service.revoke_all(db, current_user.id, _current_session_id(request))
    await db.commit()
    return MessageResponse(message=f"Signed out of {revoked} other session(s)")


# --------------------------------------------------------------------- webauthn


async def _assert_may_manage_passkeys(db: AsyncSession, request: Request, user: User) -> None:
    """Once a staff member has a passkey, only a session proved with it may add
    or remove one; otherwise a stolen password could enrol the thief's own."""
    if await staff_access_service.requires_passkey(db, user) and not (
        await staff_access_service.is_session_verified(db, user, _current_session_id(request))
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=staff_access_service.REFUSALS["sign_in_again"]
        )


@router.post("/webauthn/register/options")
async def webauthn_register_options(
    request: Request, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    await _assert_may_manage_passkeys(db, request, current_user)
    options = await webauthn_service.registration_options(db, current_user)
    return {"options": options}


@router.post("/webauthn/register/verify", response_model=WebauthnCredentialRead)
async def webauthn_register_verify(
    payload: WebauthnRegistrationVerify,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> WebauthnCredentialRead:
    await _assert_may_manage_passkeys(db, request, current_user)
    is_first = await staff_access_service.passkey_count(db, current_user) == 0
    record = await webauthn_service.verify_registration(
        db, current_user, payload.credential, payload.device_name, request
    )
    # Registering the first one is the proof for the session that did it.
    if current_user.is_platform_staff and is_first:
        await staff_access_service.mark_session_verified(db, _current_session_id(request))
        await db.commit()
        await db.refresh(record)
    return WebauthnCredentialRead.model_validate(record)


@router.get("/webauthn/credentials", response_model=list[WebauthnCredentialRead])
async def webauthn_list_credentials(
    current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> list[WebauthnCredentialRead]:
    records = await webauthn_service.list_credentials(db, current_user)
    return [WebauthnCredentialRead.model_validate(record) for record in records]


@router.delete("/webauthn/credentials/{credential_id}", response_model=MessageResponse)
async def webauthn_delete_credential(
    credential_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    await _assert_may_manage_passkeys(db, request, current_user)
    if (
        settings.ADMIN_PASSKEY_REQUIRED
        and current_user.is_platform_staff
        and await staff_access_service.passkey_count(db, current_user) <= 1
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Add another passkey before removing your only one",
        )
    await webauthn_service.delete_credential(db, current_user, credential_id, request)
    return MessageResponse(message="Passkey removed")


def _current_session_id(request: Request) -> uuid.UUID | None:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    payload = decode_token(header.split(" ", 1)[1])
    if not payload or not payload.get("sid"):
        return None
    try:
        return uuid.UUID(payload["sid"])
    except ValueError:
        return None
