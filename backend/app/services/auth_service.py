import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import redis_client
from app.core.security import (
    generate_url_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.models.notification import NotificationChannel, NotificationType
from app.models.organization import OperatingMode, Organization, SubscriptionPlan
from app.models.security import SecurityEventType
from app.models.session import TokenPurpose, VerificationToken
from app.models.user import DEFAULT_INACTIVITY_TIMEOUT_MINUTES, User, UserRole
from app.schemas.auth import (
    GoogleAuthResponse,
    GoogleRegisterRequest,
    LoginChallengeResponse,
    LoginRequest,
    MessageResponse,
    PinEnrollRequest,
    PinLoginRequest,
    RegisterRequest,
    TokenResponse,
)
from app.schemas.handover import HandoverCode
from app.services import (
    access_service,
    audit_service,
    notification_service,
    otp_service,
    referral_service,
    security_service,
    session_service,
    staff_access_service,
    webauthn_service,
)
from app.services.google_oauth import verify_google_credential
from app.services.notifications import get_email_notifier, get_sms_notifier, normalize_phone

LOGIN_OTP_PURPOSE = "login"
PHONE_VERIFICATION_PURPOSE = "phone_verification"

# Roles with nobody above them in the organisation. In manual delivery a code is
# handed over by someone more senior, so for these accounts there is no one who
# could hand it over — and a code the owner issues to themselves proves nothing.
# They sign in on password, trusted device and the new-device alert until SMS
# delivery is switched on, which brings their OTP back.
_TOP_OF_ORGANISATION_ROLES = {UserRole.OWNER, UserRole.AGENCY_ADMIN, UserRole.SYSTEM_ADMIN}

MANUAL_CODE_PROMPT = "Ask your landlord or caretaker for your sign-in code, then enter it here."
PASSKEY_PROMPT = "Use your passkey to finish signing in."

# Resending a login code costs a real SMS, so both a per-attempt cooldown and a
# hard cap per challenge exist — a lost or slow message is one tap away, but a
# stuck "resend" button (or someone poking the endpoint) cannot run up an
# unbounded bill against one login attempt.
LOGIN_OTP_RESEND_COOLDOWN_SECONDS = 30
LOGIN_OTP_RESEND_MAX_PER_CHALLENGE = 3


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return base or "org"


async def _unique_slug(db: AsyncSession, name: str) -> str:
    base = _slugify(name)
    slug = base
    while await db.scalar(select(Organization.id).where(Organization.slug == slug)):
        slug = f"{base}-{secrets.token_hex(3)}"
    return slug


def _mask_phone(phone_number: str) -> str:
    if len(phone_number) <= 6:
        return "*" * len(phone_number)
    prefix, suffix = phone_number[:4], phone_number[-2:]
    return f"{prefix}{'*' * (len(phone_number) - len(prefix) - len(suffix))}{suffix}"


def is_manual_otp() -> bool:
    return otp_service.is_manual_delivery()


def _has_no_one_above(user: User) -> bool:
    return user.role in _TOP_OF_ORGANISATION_ROLES or user.is_platform_staff


def _login_fails_key(email: str) -> str:
    return f"login_fails:{email}"


def _login_lockout_key(email: str) -> str:
    return f"login_lockout:{email}"


async def _assert_not_locked_out(email: str) -> None:
    ttl = await redis_client.ttl(_login_lockout_key(email))
    if ttl and ttl > 0:
        minutes = max(1, ttl // 60)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "message": f"Too many failed attempts. Try again in {minutes} minute(s).",
                "retry_after": int(ttl),
            },
        )


async def _register_failed_login(email: str) -> None:
    fails_key = _login_fails_key(email)
    fails = await redis_client.incr(fails_key)
    if fails == 1:
        await redis_client.expire(fails_key, settings.LOGIN_LOCKOUT_SECONDS)
    if fails >= settings.LOGIN_MAX_ATTEMPTS:
        await redis_client.set(_login_lockout_key(email), "1", ex=settings.LOGIN_LOCKOUT_SECONDS)


async def _clear_failed_logins(email: str) -> None:
    await redis_client.delete(_login_fails_key(email), _login_lockout_key(email))


async def _enforce_ip_policy(db: AsyncSession, user: User, request: Request | None) -> None:
    organization = await db.get(Organization, user.organization_id)
    client = session_service.client_ip(request)
    if organization and not security_service.ip_allowed(organization.ip_whitelist, client):
        await security_service.record_event(
            db,
            organization_id=organization.id,
            event_type=SecurityEventType.LOGIN_BLOCKED_IP,
            user_id=user.id,
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sign-in is not allowed from this network. Contact your administrator.",
        )


async def _send_phone_verification_otp(user: User) -> None:
    if is_manual_otp():
        # Nobody is there to hand a brand-new owner a code, and nothing gates on
        # a verified number. It stays unverified until SMS delivery is on.
        return
    code = await otp_service.generate_otp(PHONE_VERIFICATION_PURPOSE, str(user.id))
    message = f"Your RentFlow phone verification code is {code}. It expires in 5 minutes."
    await get_sms_notifier().send(user.phone_number, message)
    if user.email:
        await get_email_notifier().send(
            user.email,
            "Your RentFlow phone verification code",
            f"<p>Hi {user.full_name.split()[0]},</p>"
            f"<p>Your phone verification code is <strong>{code}</strong>.</p>"
            f"<p>It expires in 5 minutes. If you didn't request this, you can safely ignore it.</p>",
        )


async def issue_link_token(db: AsyncSession, user: User, purpose: TokenPurpose, ttl_hours: int) -> str:
    """Mint a single-use link token, storing only its hash."""
    raw = generate_url_token()
    db.add(
        VerificationToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=hash_token(raw),
            expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
        )
    )
    return raw


async def consume_link_token(db: AsyncSession, raw_token: str, purpose: TokenPurpose) -> VerificationToken:
    token = await db.scalar(
        select(VerificationToken).where(
            VerificationToken.token_hash == hash_token(raw_token),
            VerificationToken.purpose == purpose,
        )
    )
    if token is None or token.used_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="This link is invalid or has already been used"
        )
    if token.expires_at <= datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This link has expired")

    token.used_at = datetime.now(UTC)
    return token


async def _send_email_verification(db: AsyncSession, user: User) -> None:
    raw = await issue_link_token(
        db, user, TokenPurpose.EMAIL_VERIFICATION, settings.EMAIL_VERIFICATION_TTL_HOURS
    )
    link = f"{settings.FRONTEND_URL}/verify-email?token={raw}"
    await notification_service.send(
        db,
        recipient=notification_service.Recipient.for_user(user),
        notification_type=NotificationType.ACCOUNT,
        title="Verify your RentFlow email",
        body=(
            f"Hi {user.full_name.split()[0]}, confirm your email address to finish setting up "
            f"your RentFlow account: {link} (the link expires in "
            f"{settings.EMAIL_VERIFICATION_TTL_HOURS} hours)."
        ),
        channels=[NotificationChannel.EMAIL, NotificationChannel.WHATSAPP],
        link_path="/verify-email",
    )


async def _finish_registration(
    db: AsyncSession,
    organization: Organization,
    user: User,
    request: Request | None,
    *,
    send_email_verification: bool,
) -> TokenResponse:
    """Shared tail of both registration paths: open the session, welcome the
    user, and kick off phone verification. `send_email_verification` is False
    for Google sign-ups — Google already vouched for that email."""
    session, tokens = await session_service.create_session(db, user, request)
    # The registering device is implicitly trusted — they just proved control of
    # the account by creating it.
    await session_service.trust_device(
        db, user, session.device_fingerprint, request.headers.get("user-agent") if request else None
    )

    if send_email_verification:
        await _send_email_verification(db, user)

    await notification_service.send(
        db,
        recipient=notification_service.Recipient.for_user(user),
        notification_type=NotificationType.WELCOME,
        title=f"Welcome to RentFlow, {user.full_name.split()[0]}",
        body=(
            f"{organization.name} is set up and your 30-day free trial has started — no card needed. "
            f"Add your first property to get going: {settings.FRONTEND_URL}/properties/new"
        ),
        channels=[NotificationChannel.WHATSAPP],
        organization_id=organization.id,
    )

    await referral_service.link_signup(db, email=user.email, organization_id=organization.id)

    await db.commit()
    await db.refresh(organization)
    await db.refresh(user)

    await _send_phone_verification_otp(user)

    return tokens


async def register_organization(
    db: AsyncSession, payload: RegisterRequest, request: Request | None = None
) -> tuple[Organization, User, TokenResponse]:
    phone = normalize_phone(payload.phone_number)
    existing = await db.scalar(
        select(User).where((User.email == payload.email) | (User.phone_number == phone))
    )
    if existing:
        conflict = "email address" if existing.email == payload.email else "phone number"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"That {conflict} is already registered. Try logging in instead.",
        )

    is_agency = payload.account_type == "agency"
    role = UserRole.AGENCY_ADMIN if is_agency else UserRole.OWNER

    slug = await _unique_slug(db, payload.organization_name)
    organization = Organization(
        name=payload.organization_name,
        slug=slug,
        operating_mode=OperatingMode.AGENCY if is_agency else OperatingMode.OWNER,
        subscription_plan=SubscriptionPlan.TRIAL,
        contact_email=payload.email,
        contact_phone=phone,
    )
    access_service.start_trial(organization, days=settings.TRIAL_PERIOD_DAYS)
    db.add(organization)
    await db.flush()

    user = User(
        organization_id=organization.id,
        full_name=payload.full_name,
        email=payload.email,
        phone_number=phone,
        password_hash=hash_password(payload.password),
        role=role,
        inactivity_timeout_minutes=DEFAULT_INACTIVITY_TIMEOUT_MINUTES[role],
    )
    db.add(user)
    await db.flush()

    tokens = await _finish_registration(db, organization, user, request, send_email_verification=True)

    return organization, user, tokens


async def register_organization_with_google(
    db: AsyncSession, payload: GoogleRegisterRequest, request: Request | None = None
) -> tuple[Organization, User, TokenResponse]:
    """New-account signup via Google — not just a login shortcut for existing users.

    Google's ID token supplies a verified email and name but nothing about the
    org/account type/phone the User and Organization models require — that's
    what `payload` fills in, re-checked against the token server-side rather
    than trusted from the client.
    """
    identity = await verify_google_credential(payload.credential)
    if not identity.email_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your Google account's email address isn't verified",
        )

    phone = normalize_phone(payload.phone_number)
    existing = await db.scalar(
        select(User).where(
            (User.email == identity.email) | (User.phone_number == phone) | (User.google_sub == identity.sub)
        )
    )
    if existing:
        if existing.google_sub == identity.sub:
            conflict = "Google account"
        elif existing.email == identity.email:
            conflict = "email address"
        else:
            conflict = "phone number"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"That {conflict} is already registered. Try logging in instead.",
        )

    is_agency = payload.account_type == "agency"
    role = UserRole.AGENCY_ADMIN if is_agency else UserRole.OWNER

    slug = await _unique_slug(db, payload.organization_name)
    organization = Organization(
        name=payload.organization_name,
        slug=slug,
        operating_mode=OperatingMode.AGENCY if is_agency else OperatingMode.OWNER,
        subscription_plan=SubscriptionPlan.TRIAL,
        contact_email=identity.email,
        contact_phone=phone,
    )
    access_service.start_trial(organization, days=settings.TRIAL_PERIOD_DAYS)
    db.add(organization)
    await db.flush()

    user = User(
        organization_id=organization.id,
        full_name=identity.full_name,
        email=identity.email,
        phone_number=phone,
        password_hash="!",  # Google-only account; unusable until they set a real password
        google_sub=identity.sub,
        is_email_verified=True,  # Google already verified this
        role=role,
        inactivity_timeout_minutes=DEFAULT_INACTIVITY_TIMEOUT_MINUTES[role],
    )
    db.add(user)
    await db.flush()

    tokens = await _finish_registration(db, organization, user, request, send_email_verification=False)

    return organization, user, tokens


async def authenticate_with_google(
    db: AsyncSession, credential: str, request: Request | None = None
) -> GoogleAuthResponse:
    """Sign in with Google. Skips the SMS OTP step entirely — Google's own auth
    stands in for it, the same way a trusted device skips it today.

    Matches on a previously-linked `google_sub` first, falling back to a
    verified-email match that links the Google identity to the existing
    password account. An email Google has not verified is never trusted for
    that link — that would let anyone claim an account just by typing its
    owner's address into an unverified Google profile.
    """
    identity = await verify_google_credential(credential)
    if not identity.email_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your Google account's email address isn't verified",
        )

    user = await db.scalar(select(User).where(User.google_sub == identity.sub))
    if user is None:
        user = await db.scalar(select(User).where(User.email == identity.email))
        if user is not None:
            user.google_sub = identity.sub
            user.is_email_verified = True

    if user is None:
        return GoogleAuthResponse(
            status="needs_registration", email=identity.email, full_name=identity.full_name
        )

    if not user.is_active or user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    await _enforce_ip_policy(db, user, request)

    fingerprint = session_service.request_fingerprint(request)
    was_known = await session_service.is_known_device(db, user, fingerprint)

    if await staff_access_service.requires_passkey(db, user):
        challenge_token = await otp_service.create_login_challenge(str(user.id), device_was_known=was_known)
        webauthn_options = await webauthn_service.authentication_options_for_login(db, challenge_token, user)
        await db.commit()
        return GoogleAuthResponse(
            status="passkey_required", challenge_token=challenge_token, webauthn_options=webauthn_options
        )

    tokens = await _finalize_login(db, user, request, remember_device=False, device_was_known=was_known)

    return GoogleAuthResponse(status="signed_in", tokens=tokens)


async def initiate_login(
    db: AsyncSession, payload: LoginRequest, request: Request | None = None
) -> LoginChallengeResponse:
    """Step 1 of login: verify the password, then either hand over tokens (trusted
    device) or dispatch an OTP."""
    await _assert_not_locked_out(payload.email)

    user = await db.scalar(select(User).where(User.email == payload.email))
    if not user or not verify_password(payload.password, user.password_hash):
        await _register_failed_login(payload.email)
        if user:
            # An unknown email carries no organization to attribute the attempt
            # to, and recording one would double as an enumeration oracle.
            await security_service.record_event(
                db,
                organization_id=user.organization_id,
                event_type=SecurityEventType.LOGIN_FAILED,
                user_id=user.id,
                request=request,
            )
            await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_active or user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    await _enforce_ip_policy(db, user, request)
    await _clear_failed_logins(payload.email)

    fingerprint = session_service.request_fingerprint(request)
    was_known = await session_service.is_known_device(db, user, fingerprint)

    # A staff member with a passkey is asked for it every time, whatever follows.
    passkey_only = await staff_access_service.requires_passkey(db, user)

    # OTP is bypassed when REQUIRE_OTP=false (dev/no-SMS-credentials mode)
    # or when the device is already trusted ("remember this device" was ticked
    # on a previous login from this browser).
    if not passkey_only and (
        not settings.REQUIRE_OTP
        or await session_service.is_trusted_device(db, user, fingerprint)
        or (is_manual_otp() and _has_no_one_above(user))
    ):
        tokens = await _finalize_login(db, user, request, remember_device=False, device_was_known=was_known)
        return LoginChallengeResponse(otp_required=False, message="Signed in successfully", tokens=tokens)

    manual = is_manual_otp()
    if not manual and not passkey_only:
        code = await otp_service.generate_otp(LOGIN_OTP_PURPOSE, str(user.id))
        await get_sms_notifier().send(
            user.phone_number, f"Your RentFlow login code is {code}. It expires in 5 minutes."
        )
    # In manual delivery no code is made here: it would overwrite the one the
    # landlord already issued for this person.
    challenge_token = await otp_service.create_login_challenge(
        str(user.id), remember_device=payload.remember_device, device_was_known=was_known
    )

    # Biometric login (US-108) rides the same challenge as an alternative to the
    # SMS code — offered only when this user has a passkey registered, so an
    # account with none never sees a dead-end "use your fingerprint" button.
    webauthn_options = await webauthn_service.authentication_options_for_login(db, challenge_token, user)

    await db.commit()

    return LoginChallengeResponse(
        otp_required=True,
        challenge_token=challenge_token,
        expires_in=otp_service.code_ttl_seconds(),
        message=(
            PASSKEY_PROMPT
            if passkey_only
            else MANUAL_CODE_PROMPT if manual else f"Enter the code sent to {_mask_phone(user.phone_number)}"
        ),
        delivery="passkey" if passkey_only else "manual" if manual else "sms",
        webauthn_options=webauthn_options,
    )


async def resend_login_otp(db: AsyncSession, challenge_token: str) -> MessageResponse:
    """Send a fresh code for a login already in progress — no password needed.

    Safe to expose without re-authenticating: `challenge_token` only exists
    because `initiate_login` already checked the password, so this cannot be
    used to probe for a valid account or bypass anything. What it must guard
    against instead is cost — every call sends a real SMS.
    """
    challenge = await otp_service.resolve_login_challenge(challenge_token)
    if not challenge:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Login session expired — please log in again"
        )
    user_id = challenge["user_id"]

    user = await db.get(User, user_id)
    if user is not None and await staff_access_service.requires_passkey(db, user):
        return MessageResponse(message=PASSKEY_PROMPT)

    if is_manual_otp():
        # There is nothing to resend: the code comes from a person, not from us.
        return MessageResponse(message=MANUAL_CODE_PROMPT)

    cooldown_key = f"otp:resend_cooldown:login:{challenge_token}"
    if not await redis_client.set(cooldown_key, "1", ex=LOGIN_OTP_RESEND_COOLDOWN_SECONDS, nx=True):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Please wait a moment before requesting another code",
        )

    count_key = f"otp:resend_count:login:{challenge_token}"
    count = await redis_client.incr(count_key)
    if count == 1:
        await redis_client.expire(count_key, otp_service.code_ttl_seconds())
    if count > LOGIN_OTP_RESEND_MAX_PER_CHALLENGE:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many codes requested — please log in again",
        )

    user = await db.get(User, user_id)
    if not user or not user.is_active or user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    code = await otp_service.generate_otp(LOGIN_OTP_PURPOSE, str(user.id))
    await get_sms_notifier().send(
        user.phone_number, f"Your RentFlow login code is {code}. It expires in 5 minutes."
    )
    return MessageResponse(message=f"A new code was sent to {_mask_phone(user.phone_number)}")


async def complete_login(
    db: AsyncSession,
    challenge_token: str,
    otp_code: str,
    remember_device: bool = False,
    request: Request | None = None,
) -> TokenResponse:
    """Step 2 of login: verify the OTP against the challenge, then open a session."""
    challenge = await otp_service.resolve_login_challenge(challenge_token)
    if not challenge:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Login session expired — please log in again"
        )

    user_id = challenge["user_id"]
    if not await otp_service.verify_otp(LOGIN_OTP_PURPOSE, user_id, otp_code):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired code")

    await otp_service.consume_login_challenge(challenge_token)

    user = await db.get(User, user_id)
    if not user or not user.is_active or user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")
    if await staff_access_service.requires_passkey(db, user):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Use your passkey to sign in")

    return await _finalize_login(
        db,
        user,
        request,
        remember_device=remember_device or challenge["remember_device"],
        device_was_known=challenge["device_was_known"],
    )


async def complete_login_with_webauthn(
    db: AsyncSession,
    challenge_token: str,
    credential: dict,
    remember_device: bool = False,
    request: Request | None = None,
) -> TokenResponse:
    """Step 2 of login via biometric/passkey instead of the SMS OTP (US-108).

    Rides the same login challenge `initiate_login` created — whichever of the
    OTP or the passkey assertion is submitted first completes the login; the
    other is simply never consumed.
    """
    challenge = await otp_service.resolve_login_challenge(challenge_token)
    if not challenge:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Login session expired — please log in again"
        )

    user = await db.get(User, challenge["user_id"])
    if not user or not user.is_active or user.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive")

    await webauthn_service.verify_login_assertion(db, challenge_token, credential, user)
    await otp_service.consume_login_challenge(challenge_token)

    return await _finalize_login(
        db,
        user,
        request,
        remember_device=remember_device or challenge["remember_device"],
        device_was_known=challenge["device_was_known"],
        passkey_verified=user.is_platform_staff,
    )


async def _finalize_login(
    db: AsyncSession,
    user: User,
    request: Request | None,
    *,
    remember_device: bool,
    device_was_known: bool,
    passkey_verified: bool = False,
) -> TokenResponse:
    session, tokens = await session_service.create_session(db, user, request)
    if passkey_verified:
        session.passkey_verified_at = datetime.now(UTC)
    user.last_login_at = datetime.now(UTC)

    if remember_device:
        await session_service.trust_device(
            db, user, session.device_fingerprint, request.headers.get("user-agent") if request else None
        )

    if not device_was_known:
        await notification_service.send(
            db,
            recipient=notification_service.Recipient.for_user(user),
            notification_type=NotificationType.SUSPICIOUS_LOGIN,
            title="New sign-in to your RentFlow account",
            body=(
                f"A new sign-in was detected on {session.device_name}"
                f"{f' from {session.ip_address}' if session.ip_address else ''} at "
                f"{datetime.now(UTC).strftime('%d %b %Y %H:%M')} UTC. "
                "If this wasn't you, change your password and revoke the session immediately."
            ),
            channels=[NotificationChannel.WHATSAPP],
        )

    await db.commit()
    return tokens


async def verify_phone(db: AsyncSession, user: User, otp_code: str) -> User:
    if user.is_phone_verified:
        return user

    if not await otp_service.verify_otp(PHONE_VERIFICATION_PURPOSE, str(user.id), otp_code):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired code")

    user.is_phone_verified = True
    await db.commit()
    await db.refresh(user)
    return user


async def resend_phone_verification(user: User) -> None:
    if not user.is_phone_verified:
        await _send_phone_verification_otp(user)


async def verify_email(db: AsyncSession, raw_token: str) -> User:
    token = await consume_link_token(db, raw_token, TokenPurpose.EMAIL_VERIFICATION)
    user = await db.get(User, token.user_id) if token.user_id else None
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    user.is_email_verified = True
    await db.commit()
    await db.refresh(user)
    return user


async def resend_email_verification(db: AsyncSession, email: str) -> None:
    """Always succeeds from the caller's point of view — a differing response would
    let an attacker enumerate registered addresses."""
    user = await db.scalar(select(User).where(User.email == email))
    if user and not user.is_email_verified:
        await _send_email_verification(db, user)
        await db.commit()


async def request_password_reset(db: AsyncSession, email: str) -> None:
    user = await db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active:
        return  # Silent, for the same enumeration reason.

    raw = await issue_link_token(db, user, TokenPurpose.PASSWORD_RESET, settings.PASSWORD_RESET_TTL_HOURS)
    link = f"{settings.FRONTEND_URL}/reset-password?token={raw}"
    await notification_service.send(
        db,
        recipient=notification_service.Recipient.for_user(user),
        notification_type=NotificationType.ACCOUNT,
        title="Reset your RentFlow password",
        body=(
            f"Use this link to set a new password: {link}\n"
            f"It expires in {settings.PASSWORD_RESET_TTL_HOURS} hours. "
            "If you didn't ask for this, you can safely ignore it."
        ),
        channels=[NotificationChannel.SMS, NotificationChannel.EMAIL],
    )
    await db.commit()


async def reset_password(db: AsyncSession, raw_token: str, new_password: str) -> None:
    token = await consume_link_token(db, raw_token, TokenPurpose.PASSWORD_RESET)
    user = await db.get(User, token.user_id) if token.user_id else None
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Account not found")

    user.password_hash = hash_password(new_password)
    # A password reset invalidates every existing session — that is the whole point.
    await session_service.revoke_all(db, user.id)
    await db.commit()


async def create_portal_user(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    full_name: str,
    phone_number: str,
    email: str | None,
    role: UserRole,
) -> User:
    """Create a user account for an owner portal invitation (US-038).

    The user has no password yet — they set one via the invitation link.
    """
    phone = normalize_phone(phone_number)
    # Ensure no duplicate phone
    existing = await db.scalar(select(User).where(User.phone_number == phone))
    if existing:
        # Return existing user if already a portal user for this org
        if existing.organization_id == organization_id:
            return existing
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That phone number is already registered",
        )

    user = User(
        organization_id=organization_id,
        full_name=full_name,
        email=email or f"portal-{uuid.uuid4().hex[:8]}@rentflow.local",
        phone_number=phone,
        password_hash="!",  # Unusable until they set a password via invite link
        role=role,
        inactivity_timeout_minutes=DEFAULT_INACTIVITY_TIMEOUT_MINUTES[role],
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def issue_login_code(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    issuer: User,
    target: User,
    request: Request | None = None,
) -> HandoverCode:
    """Make a one-time sign-in code for `target` and hand it to `issuer` to pass on.

    The code is shown once and never stored in the clear (it lives in Redis like
    any other OTP). A new code cancels the previous one. The audit entry records
    who issued a code to whom, never the code itself.
    """
    if target.organization_id != organization_id:
        # 404, not 403: a caller must not learn another organisation's users exist.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == issuer.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A code you issue to yourself proves nothing. Ask someone above you instead.",
        )
    if not target.is_active or target.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That account is disabled")
    if _has_no_one_above(target):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Owners and administrators do not use handed-over codes.",
        )

    code = await otp_service.generate_otp(LOGIN_OTP_PURPOSE, str(target.id))
    minutes = otp_service.code_ttl_seconds() // 60
    audit_service.record(
        db,
        organization_id=target.organization_id,
        action="user.sign_in_code_issued",
        entity_type="user",
        entity_id=target.id,
        actor=issuer,
        summary=f"Issued a one-time sign-in code to {target.full_name}",
        request=request,
    )
    await db.commit()
    return HandoverCode(
        code=code,
        message=(
            f"Hi {target.full_name.split()[0]}, your RentFlow sign-in code is {code}. "
            f"It works once and expires in {minutes} minutes. Do not share it."
        ),
        phone_number=normalize_phone(target.phone_number),
        recipient_name=target.full_name,
        expires_in_seconds=otp_service.code_ttl_seconds(),
    )


async def issue_phone_code(
    db: AsyncSession,
    *,
    issuer: User,
    target: User,
    request: Request | None = None,
) -> HandoverCode:
    """Make a one-time code that proves `target` holds the phone number on their account.

    For RentFlow staff to send from their own phone while SMS delivery is off. The
    owner types it into Settings and the ordinary phone check does the rest. A new
    code cancels the previous one. The audit entry records who made a code for
    whom, never the code itself.
    """
    if target.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == issuer.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A code you make for yourself proves nothing.",
        )
    if target.is_phone_verified:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That phone is already verified")

    code = await otp_service.generate_otp(PHONE_VERIFICATION_PURPOSE, str(target.id))
    minutes = otp_service.code_ttl_seconds() // 60
    audit_service.record(
        db,
        organization_id=target.organization_id,
        action="user.phone_code_issued",
        entity_type="user",
        entity_id=target.id,
        actor=issuer,
        summary=f"RentFlow staff made a phone verification code for {target.full_name}",
        request=request,
    )
    await db.commit()
    return HandoverCode(
        code=code,
        message=(
            f"Hi {target.full_name.split()[0]}, your RentFlow phone verification code is {code}. "
            "Enter it in RentFlow under Settings to confirm this number. "
            f"It works once and expires in {minutes} minutes. Do not share it."
        ),
        phone_number=normalize_phone(target.phone_number),
        recipient_name=target.full_name,
        expires_in_seconds=otp_service.code_ttl_seconds(),
    )


# ------------------------------------------------------------ caretaker PIN

PIN_REJECTED = (
    "That phone number and PIN do not match on this phone. If you have a new phone or "
    "forgot your PIN, ask your landlord or caretaker for a sign-in code."
)
PIN_LOCKED = "Too many wrong PINs. Ask your landlord or caretaker for a new sign-in code."


def _pin_lock_key(phone: str) -> str:
    # Shares the password lockout's machinery under a name of its own, so wrong
    # PINs never lock someone out of a password sign-in or the reverse.
    return f"pin:{phone}"


def _pin_day_key(user_id: uuid.UUID) -> str:
    return f"pin_fails_day:{user_id}"


async def _caretaker_by_phone(db: AsyncSession, phone: str) -> User | None:
    user = await db.scalar(select(User).where(User.phone_number == phone))
    if user is None or user.role != UserRole.CARETAKER:
        return None
    if not user.is_active or user.deleted_at is not None:
        return None
    return user


async def pin_login(
    db: AsyncSession, payload: PinLoginRequest, request: Request | None = None
) -> TokenResponse:
    """Sign a caretaker in with their phone number and PIN.

    Only from a phone registered to them. A browser that is not registered gets
    the same answer as a wrong PIN and is not counted against the account, so
    someone who only knows a number can neither guess PINs nor lock the real
    caretaker out. A registered phone gets 5 tries per 5 minutes and a hard cap
    per day, after which only a freshly handed-over code unlocks it.
    """
    phone = normalize_phone(payload.phone_number)
    lock_key = _pin_lock_key(phone)
    await _assert_not_locked_out(lock_key)

    user = await _caretaker_by_phone(db, phone)
    fingerprint = session_service.request_fingerprint(request)
    if (
        user is None
        or not user.pin_hash
        or not await session_service.has_registered_device(db, user, fingerprint)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=PIN_REJECTED)

    day_key = _pin_day_key(user.id)
    if int(await redis_client.get(day_key) or 0) >= settings.PIN_MAX_FAILURES_PER_DAY:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=PIN_LOCKED)

    await _enforce_ip_policy(db, user, request)

    if not verify_password(payload.pin, user.pin_hash):
        await _register_failed_login(lock_key)
        if await redis_client.incr(day_key) == 1:
            await redis_client.expire(day_key, 86400)
        await security_service.record_event(
            db,
            organization_id=user.organization_id,
            event_type=SecurityEventType.LOGIN_FAILED,
            user_id=user.id,
            request=request,
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=PIN_REJECTED)

    await _clear_failed_logins(lock_key)
    await redis_client.delete(day_key)
    return await _finalize_login(db, user, request, remember_device=False, device_was_known=True)


async def pin_enroll(
    db: AsyncSession, payload: PinEnrollRequest, request: Request | None = None
) -> TokenResponse:
    """Choose a PIN on this phone, proved by a code the landlord handed over.

    This phone becomes the caretaker's phone: every other session and registered
    phone is cancelled, so a lost phone stops working the moment its replacement
    is set up. Any lockout from wrong PINs is cleared.
    """
    phone = normalize_phone(payload.phone_number)
    fingerprint = session_service.request_fingerprint(request)
    if fingerprint is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This phone could not be identified. Open RentFlow in your phone's browser.",
        )

    user = await _caretaker_by_phone(db, phone)
    if user is None or not await otp_service.verify_otp(LOGIN_OTP_PURPOSE, str(user.id), payload.code):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired code")

    await _enforce_ip_policy(db, user, request)

    user.pin_hash = hash_password(payload.pin)
    await session_service.revoke_all(db, user.id)
    await session_service.revoke_all_devices(db, user.id)
    await session_service.trust_device(
        db,
        user,
        fingerprint,
        request.headers.get("user-agent") if request else None,
        days=settings.PIN_DEVICE_TRUST_DAYS,
    )
    await _clear_failed_logins(_pin_lock_key(phone))
    await redis_client.delete(_pin_day_key(user.id))
    audit_service.record(
        db,
        organization_id=user.organization_id,
        action="user.pin_set",
        entity_type="user",
        entity_id=user.id,
        actor=user,
        summary=f"{user.full_name} set a sign-in PIN on a new phone",
        request=request,
    )
    return await _finalize_login(db, user, request, remember_device=False, device_was_known=True)
