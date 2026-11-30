import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.pin import PIN_RULE_MESSAGE, is_acceptable_pin
from app.schemas.organization import OrganizationRead
from app.schemas.user import UserRead


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=255)
    organization_name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    phone_number: str = Field(min_length=10, max_length=32, description="E.164 format, e.g. +2547XXXXXXXX")
    password: str = Field(min_length=8, max_length=72, description="Max 72 bytes — bcrypt's hard limit")
    account_type: str = Field(default="owner", pattern="^(owner|agency)$")


class LoginRequest(BaseModel):
    email: EmailStr
    password: str
    remember_device: bool = False


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int | None = None
    inactivity_timeout_minutes: int | None = None


class RefreshRequest(BaseModel):
    refresh_token: str


class RegisterResponse(BaseModel):
    organization: OrganizationRead
    user: UserRead
    tokens: TokenResponse


class LoginChallengeResponse(BaseModel):
    """Either a 2FA challenge (`otp_required=True`) or, on a trusted device, the
    tokens straight away."""

    otp_required: bool = True
    challenge_token: str | None = None
    expires_in: int | None = None
    message: str
    tokens: TokenResponse | None = None
    # "manual" means no SMS was sent: the code comes from a landlord or
    # caretaker, so the screen has to say that instead of "check your SMS".
    # "passkey" means no code will do: platform staff finish with a passkey.
    delivery: str = "sms"
    # Set only when this user has a passkey registered (US-108) — the frontend
    # offers it as an alternative to the SMS code, never a replacement for it.
    webauthn_options: str | None = None


class VerifyLoginOtpRequest(BaseModel):
    challenge_token: str
    otp_code: str = Field(min_length=4, max_length=8)
    remember_device: bool = False


class ResendLoginOtpRequest(BaseModel):
    challenge_token: str


class PinLoginRequest(BaseModel):
    """Caretaker sign-in from the phone they registered: number and PIN."""

    phone_number: str = Field(min_length=9, max_length=32)
    pin: str = Field(pattern=r"^\d{6}$")


class PinEnrollRequest(BaseModel):
    """Choose a PIN on this phone with a code the landlord handed over.

    Used on a new phone, after a forgotten PIN, or the first time for a
    caretaker who already had a password.
    """

    phone_number: str = Field(min_length=9, max_length=32)
    code: str = Field(min_length=4, max_length=8)
    pin: str

    @field_validator("pin")
    @classmethod
    def _pin_is_acceptable(cls, value: str) -> str:
        if not is_acceptable_pin(value):
            raise ValueError(PIN_RULE_MESSAGE)
        return value


class GoogleAuthRequest(BaseModel):
    credential: str = Field(description="The ID token Google Identity Services hands back on sign-in")


class GoogleAuthResponse(BaseModel):
    """Existing accounts (matched by Google's `sub`, or by a verified email
    already on file) sign in immediately — Google's own auth stands in for the
    SMS OTP step. An unrecognized Google account gets `needs_registration`
    plus the details Google can supply, so the frontend can collect the rest
    (org name, account type, phone) via `POST /auth/google/register`."""

    status: str = Field(description="'signed_in', 'needs_registration' or 'passkey_required'")
    tokens: TokenResponse | None = None
    email: EmailStr | None = None
    full_name: str | None = None
    # Set with 'passkey_required', to finish through `/login/verify-webauthn`.
    challenge_token: str | None = None
    webauthn_options: str | None = None


class GoogleRegisterRequest(BaseModel):
    credential: str
    organization_name: str = Field(min_length=2, max_length=255)
    phone_number: str = Field(min_length=10, max_length=32, description="E.164 format, e.g. +2547XXXXXXXX")
    account_type: str = Field(default="owner", pattern="^(owner|agency)$")


class VerifyLoginWebauthnRequest(BaseModel):
    challenge_token: str
    credential: dict
    remember_device: bool = False


class WebauthnRegistrationVerify(BaseModel):
    credential: dict
    device_name: str = Field(default="Passkey", max_length=255)


class WebauthnCredentialRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_name: str
    created_at: datetime
    last_used_at: datetime | None


class VerifyPhoneRequest(BaseModel):
    otp_code: str = Field(min_length=4, max_length=8)


class VerifyEmailRequest(BaseModel):
    token: str


class ResendEmailVerificationRequest(BaseModel):
    email: EmailStr


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=72)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)


class LogoutRequest(BaseModel):
    refresh_token: str | None = None


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    device_name: str
    ip_address: str | None
    location: str | None
    last_active_at: datetime
    created_at: datetime
    expires_at: datetime
    is_current: bool = False


class MessageResponse(BaseModel):
    message: str
