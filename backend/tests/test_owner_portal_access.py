"""An agency's owner client may see their own portfolio, and nothing else.

The portal role is read-only, but read-only is not the same as scoped: only the
portal summary narrows its answer to the properties that owner holds.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agency import OwnerProfile
from app.models.property import Property
from app.models.user import User, UserRole
from tests.conftest import Actor, unique_phone
from tests.test_maintenance import make_request
from tests.test_otp_handover import _caretaker
from tests.test_portfolio import make_property, make_unit


async def portal_owner_with_a_property(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> tuple[Actor, dict, dict]:
    """A portal owner holding one property, in an agency that also manages another."""
    theirs = await make_property(owner, name="Their Court")
    someone_elses = await make_property(owner, name="Someone Else Plaza")
    unit = await make_unit(owner, someone_elses["id"])
    await make_request(owner, {"unit": unit}, title="Another owner's leak")

    actor, _, _ = await _caretaker(owner, client, db)
    user_id = uuid.UUID(actor.user["id"])
    profile = OwnerProfile(
        organization_id=uuid.UUID(owner.user["organization_id"]),
        reference_code=f"OWN-{uuid.uuid4().hex[:6]}",
        full_name="Mary Owner",
        phone_number=unique_phone(),
        portal_user_id=user_id,
    )
    db.add(profile)
    await db.flush()
    await db.execute(update(User).where(User.id == user_id).values(role=UserRole.OWNER_PORTAL_USER))
    await db.execute(
        update(Property).where(Property.id == uuid.UUID(theirs["id"])).values(owner_profile_id=profile.id)
    )
    await db.commit()
    return actor, theirs, someone_elses


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/maintenance",
        "/api/v1/maintenance/analytics",
        "/api/v1/properties",
        "/api/v1/units",
        "/api/v1/tenancies",
        "/api/v1/payments",
        "/api/v1/invoices",
        "/api/v1/arrears",
        "/api/v1/dashboard/financial",
        "/api/v1/search?q=Someone",
        "/api/v1/customer-success/feature-board",
        "/api/v1/customer-success/onboarding",
        "/api/v1/saved-views?entity_type=units",
        # These do not pass the organisation gate; they have guards of their own.
        "/api/v1/portal/home",
        "/api/v1/internal/users",
    ],
)
async def test_a_portal_owner_cannot_read_agency_wide_data(
    path: str, owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    portal, _, _ = await portal_owner_with_a_property(owner, client, db)

    response = await portal.get(path)

    assert response.status_code == 403, f"{path} returned {response.status_code}: {response.text[:300]}"


async def test_the_portal_summary_covers_only_their_own_property(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    portal, _, _ = await portal_owner_with_a_property(owner, client, db)

    response = await portal.get("/api/v1/agency/owner-portal/summary")

    assert response.status_code == 200, response.text
    assert "Their Court" in response.text
    assert "Someone Else Plaza" not in response.text


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/auth/me",
        "/api/v1/auth/sessions",
        "/api/v1/organizations/me",
        "/api/v1/notifications",
        "/api/v1/notifications/unread-count",
        "/api/v1/notifications/preferences",
        "/api/v1/push/vapid-key",
        "/api/v1/customer-success/help/articles",
        "/api/v1/customer-success/changelog",
        "/api/v1/customer-success/changelog/unseen-count",
    ],
)
async def test_a_portal_owner_can_still_use_their_own_screens(
    path: str, owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    portal, _, _ = await portal_owner_with_a_property(owner, client, db)

    response = await portal.get(path)

    assert response.status_code == 200, f"{path} returned {response.status_code}: {response.text[:300]}"
