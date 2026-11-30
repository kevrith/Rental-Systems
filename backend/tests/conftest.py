import asyncio
import os
import secrets
import uuid
from collections.abc import AsyncGenerator, Generator
from datetime import UTC, datetime
from typing import Any

import fakeredis
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.core.rls import enable_statements
from app.main import app
from app.models.session import UserSession
from app.models.user import User, UserRole
from app.models.webauthn import WebauthnCredential
from app.services import notifications

# Tests run against a scratch database created and dropped per session, so they
# never touch the developer's working data.
TEST_DB_NAME = f"rentflow_test_{uuid.uuid4().hex[:8]}"


def _swap_database(url: str, name: str) -> str:
    base, _, _ = url.rpartition("/")
    return f"{base}/{name}"


TEST_DATABASE_URL = _swap_database(settings.DATABASE_URL, TEST_DB_NAME)
ADMIN_DATABASE_URL = _swap_database(settings.DATABASE_URL, "postgres")


async def _create_database() -> None:
    admin = create_async_engine(ADMIN_DATABASE_URL, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.exec_driver_sql(f'CREATE DATABASE "{TEST_DB_NAME}"')
    await admin.dispose()

    engine = create_async_engine(TEST_DATABASE_URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # The schema comes from the models, but the RLS policies come from the
        # same source the migration uses — otherwise the RLS tests would be
        # checking policies that only exist in tests.
        for statement in enable_statements():
            await conn.execute(text(statement))
    await engine.dispose()


async def _drop_database() -> None:
    admin = create_async_engine(ADMIN_DATABASE_URL, isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.exec_driver_sql(
            f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            f"WHERE datname = '{TEST_DB_NAME}' AND pid <> pg_backend_pid()"
        )
        await conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{TEST_DB_NAME}"')
    await admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _database() -> Generator[None, None, None]:
    """Create the scratch database once per run.

    Deliberately a *sync* fixture driving its own throwaway loop: asyncpg
    connections cannot cross event loops, and every other async fixture and test
    shares the per-test function loop. Owning a private loop here keeps the two
    from ever meeting.
    """
    asyncio.run(_create_database())
    yield
    asyncio.run(_drop_database())


@pytest_asyncio.fixture
async def db_engine(_database):
    # NullPool: every connection is opened and closed within the test's own event
    # loop, so no asyncpg connection is ever handed to a loop that didn't create it.
    engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db(db_engine) -> AsyncGenerator[AsyncSession, None]:
    factory = async_sessionmaker(bind=db_engine, expire_on_commit=False, autoflush=False)
    async with factory() as session:
        yield session


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> fakeredis.FakeAsyncRedis:
    """One shared fake Redis per test, patched into every module that holds a
    reference to the real client."""
    client = fakeredis.FakeAsyncRedis(decode_responses=True)
    for module in (
        "app.core.redis",
        "app.services.otp_service",
        "app.services.auth_service",
        "app.services.mpesa_service",
        "app.services.paystack_service",
        "app.services.api_key_service",
        "app.services.ai_service",
        "app.services.webauthn_service",
        "app.services.ocr_service",
        "app.api.v1.endpoints.portal",
        "app.core.rate_limit",
    ):
        monkeypatch.setattr(f"{module}.redis_client", client, raising=False)
    return client


@pytest.fixture(autouse=True)
def offline_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the suite off the network.

    A developer's `.env` carries real Africa's Talking, Resend and WhatsApp
    credentials, and `settings` is loaded from it here just as it is in the app.
    Without this the suite sends live SMS and email on every run — slow enough to
    take the wall time from a couple of minutes to twenty-plus, dependent on a
    provider being reachable, and one un-blacklisted fixture number away from
    texting a real person at RentFlow's expense.

    Blanking the credentials selects each provider's existing Console fallback,
    which is the same path CI takes with no secrets configured — so this changes
    which transport runs, never which notifications the app decides to send. The
    `lru_cache`d selectors are cleared either side because they memoise the
    choice on first use.
    """
    for name in (
        "AFRICAS_TALKING_USERNAME",
        "AFRICAS_TALKING_API_KEY",
        "RESEND_API_KEY",
        "WHATSAPP_API_TOKEN",
        "WHATSAPP_PHONE_NUMBER_ID",
    ):
        monkeypatch.setattr(settings, name, None)

    notifications.get_sms_notifier.cache_clear()
    notifications.get_email_notifier.cache_clear()
    yield
    notifications.get_sms_notifier.cache_clear()
    notifications.get_email_notifier.cache_clear()


@pytest.fixture(autouse=True)
def sms_otp_delivery(monkeypatch: pytest.MonkeyPatch) -> None:
    """Default the suite to texted codes.

    Production defaults to `OTP_DELIVERY=manual` (a landlord or caretaker hands
    the code over), but most of the suite predates that and describes the texted
    flow. Tests for the handover flow ask for it with `manual_otp_delivery`.
    """
    monkeypatch.setattr(settings, "OTP_DELIVERY", "sms")


@pytest.fixture
def manual_otp_delivery(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "OTP_DELIVERY", "manual")


@pytest.fixture(autouse=True)
def no_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn off the application rate limiter for the suite.

    Tests fire hundreds of requests a second at the app on purpose, and several
    deliberately hammer one endpoint to prove a lockout or a duplicate guard
    works. Leaving the limiter on would make those fail for the wrong reason.
    `tests/test_rate_limit.py` switches it back on for its own cases.
    """
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


@pytest.fixture(autouse=True)
def local_storage(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """Point file storage at a temp directory and reset the cached backend."""
    from app.services import storage_service

    storage_service.get_storage.cache_clear()
    monkeypatch.setattr(settings, "LOCAL_STORAGE_DIR", str(tmp_path / "uploads"))
    yield
    storage_service.get_storage.cache_clear()


@pytest_asyncio.fixture
async def client(db_engine) -> AsyncGenerator[AsyncClient, None]:
    factory = async_sessionmaker(bind=db_engine, expire_on_commit=False, autoflush=False)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client
    app.dependency_overrides.clear()


# --------------------------------------------------------------- credentials

# Test credentials are generated per run, never written down. They exist only
# for a scratch database that is dropped when the run ends, and no literal
# password belongs in a committed file.
TEST_PASSWORD = os.environ.get("TEST_PASSWORD") or f"pw-{secrets.token_urlsafe(16)}"


def fresh_password() -> str:
    """A distinct password, for tests that need to change or compare one."""
    return f"pw-{secrets.token_urlsafe(16)}"


# ------------------------------------------------------------------------ helpers


class Actor:
    """A logged-in user plus a client pre-loaded with their bearer token."""

    def __init__(self, client: AsyncClient, tokens: dict[str, Any], user: dict[str, Any]):
        self.client = client
        self.tokens = tokens
        self.user = user

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens['access_token']}"}

    async def get(self, url: str, **kwargs):
        return await self.client.get(url, headers=self.headers, **kwargs)

    async def post(self, url: str, **kwargs):
        return await self.client.post(url, headers=self.headers, **kwargs)

    async def patch(self, url: str, **kwargs):
        return await self.client.patch(url, headers=self.headers, **kwargs)

    async def put(self, url: str, **kwargs):
        return await self.client.put(url, headers=self.headers, **kwargs)

    async def delete(self, url: str, **kwargs):
        return await self.client.delete(url, headers=self.headers, **kwargs)


_counter = 0


def unique_suffix() -> str:
    global _counter
    _counter += 1
    return f"{uuid.uuid4().hex[:6]}{_counter}"


def unique_phone() -> str:
    """A distinct, valid Kenyan mobile number per call.

    Phone numbers are globally unique in `users`, and the test database is shared
    across the whole run, so a counter — not randomness — is what guarantees no
    collision.
    """
    global _counter
    _counter += 1
    return f"+2547{_counter:08d}"


async def register_owner(client: AsyncClient, *, organization_name: str = "Acacia Rentals") -> Actor:
    suffix = unique_suffix()
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "full_name": "Jane Wanjiru",
            "organization_name": f"{organization_name} {suffix}",
            "email": f"owner-{suffix}@example.com",
            "phone_number": unique_phone(),
            "password": TEST_PASSWORD,
            "account_type": "owner",
        },
    )
    assert response.status_code == 201, response.text
    data = response.json()
    return Actor(client, data["tokens"], data["user"])


async def make_platform_staff(db: AsyncSession, actor: Actor) -> None:
    """Make `actor` a staff member who has registered a passkey and signed in with it.

    The ceremony itself is covered by `test_staff_passkey.py`; this sets up what
    it leaves behind, for tests that are about the admin area rather than sign-in.
    """
    user = await db.get(User, uuid.UUID(actor.user["id"]))
    user.is_platform_staff = True
    db.add(
        WebauthnCredential(
            organization_id=user.organization_id,
            user_id=user.id,
            credential_id=f"test-{uuid.uuid4().hex}",
            public_key="not-a-real-key",
            device_name="Test key",
        )
    )
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id)
        .values(passkey_verified_at=datetime.now(UTC))
    )
    await db.commit()


@pytest.fixture
async def owner(client: AsyncClient) -> Actor:
    return await register_owner(client)


@pytest.fixture
async def other_owner(client: AsyncClient) -> Actor:
    """A second, unrelated organization — the counterparty in isolation tests."""
    return await register_owner(client, organization_name="Rival Holdings")


@pytest.fixture
def owner_role() -> UserRole:
    return UserRole.OWNER
