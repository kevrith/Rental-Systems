"""A caretaker can open and work with a tenant they just added.

A new tenant has no tenancy until someone puts them in a unit. Caretakers only
see tenants who live in a property they are assigned to, so before this a
caretaker who added a tenant was sent to that tenant's page and told they were
not allowed to see it. The person who added an unplaced tenant keeps access to
them; nobody else's unplaced tenants and no other property's tenants open up.
"""

import uuid

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import generate_url_token, hash_token
from app.models.session import Invitation
from tests.conftest import Actor, fresh_password, unique_phone
from tests.test_portfolio import make_property, make_unit
from tests.test_tenancy import make_tenancy, make_tenant


async def _caretaker(owner: Actor, client: AsyncClient, db: AsyncSession, property_ids: list[str]) -> Actor:
    invited = await owner.post(
        "/api/v1/team/invitations",
        json={
            "full_name": "Test Caretaker",
            "phone_number": unique_phone(),
            "role": "caretaker",
            "property_ids": property_ids,
        },
    )
    assert invited.status_code == 201, invited.text
    invitation = await db.scalar(select(Invitation).where(Invitation.id == uuid.UUID(invited.json()["id"])))
    raw = generate_url_token()
    invitation.token_hash = hash_token(raw)
    await db.commit()
    accepted = await client.post(
        "/api/v1/invitations/accept", json={"token": raw, "password": fresh_password()}
    )
    assert accepted.status_code == 200, accepted.text
    return Actor(client, accepted.json()["tokens"], accepted.json()["user"])


async def test_a_caretaker_can_open_the_tenant_they_just_added(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    mine = await make_property(owner, name="Mine")
    caretaker = await _caretaker(owner, client, db, [mine["id"]])

    tenant = await make_tenant(caretaker, full_name="Brand New")

    opened = await caretaker.get(f"/api/v1/tenants/{tenant['id']}")
    assert opened.status_code == 200, opened.text
    listed = await caretaker.get("/api/v1/tenants")
    assert tenant["id"] in [t["id"] for t in listed.json()]


async def test_a_caretaker_can_update_the_tenant_they_just_added(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    mine = await make_property(owner, name="Mine")
    caretaker = await _caretaker(owner, client, db, [mine["id"]])
    tenant = await make_tenant(caretaker)

    response = await caretaker.patch(f"/api/v1/tenants/{tenant['id']}", json={"occupation": "Teacher"})

    assert response.status_code == 200, response.text


async def test_an_unplaced_tenant_added_by_someone_else_stays_hidden(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    mine = await make_property(owner, name="Mine")
    caretaker = await _caretaker(owner, client, db, [mine["id"]])
    owners_tenant = await make_tenant(owner, full_name="Owner Added")

    opened = await caretaker.get(f"/api/v1/tenants/{owners_tenant['id']}")
    listed = await caretaker.get("/api/v1/tenants")

    assert opened.status_code == 403
    assert owners_tenant["id"] not in [t["id"] for t in listed.json()]


async def test_another_caretakers_unplaced_tenant_stays_hidden(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    mine = await make_property(owner, name="Mine")
    first = await _caretaker(owner, client, db, [mine["id"]])
    second = await _caretaker(owner, client, db, [mine["id"]])
    tenant = await make_tenant(first)

    opened = await second.get(f"/api/v1/tenants/{tenant['id']}")

    assert opened.status_code == 403


async def test_a_tenant_placed_in_an_unassigned_property_is_closed_to_the_caretaker_who_added_them(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    mine = await make_property(owner, name="Mine")
    theirs = await make_property(owner, name="Not Theirs")
    unit = await make_unit(owner, theirs["id"])
    caretaker = await _caretaker(owner, client, db, [mine["id"]])
    tenant = await make_tenant(caretaker)
    await make_tenancy(owner, tenant["id"], unit["id"])

    opened = await caretaker.get(f"/api/v1/tenants/{tenant['id']}")

    assert opened.status_code == 403
    assert "not in a property" in opened.json()["detail"]


async def test_a_tenant_placed_in_an_assigned_property_stays_open(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    mine = await make_property(owner, name="Mine")
    unit = await make_unit(owner, mine["id"])
    caretaker = await _caretaker(owner, client, db, [mine["id"]])
    tenant = await make_tenant(caretaker)
    await make_tenancy(caretaker, tenant["id"], unit["id"])

    opened = await caretaker.get(f"/api/v1/tenants/{tenant['id']}")

    assert opened.status_code == 200, opened.text
