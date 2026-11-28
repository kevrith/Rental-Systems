"""Open maintenance on the home screens: the summary and the caretaker alert."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification import Notification, NotificationChannel, NotificationType
from app.models.operations import (
    OPEN_STATUSES,
    MaintenancePriority,
    MaintenanceRequest,
    MaintenanceStatus,
)
from app.models.property import CaretakerAssignment
from app.models.user import User, UserRole
from tests.conftest import Actor
from tests.test_maintenance import make_request
from tests.test_operations import setup_portal
from tests.test_otp_handover import _caretaker
from tests.test_portfolio import make_property, make_unit

URL = "/api/v1/maintenance/open-summary"


async def a_unit(owner: Actor, name: str = "Property A") -> dict:
    prop = await make_property(owner, name=name)
    unit = await make_unit(owner, prop["id"])
    return {"property": prop, "unit": unit}


async def set_request(db: AsyncSession, request: dict, **values) -> None:
    await db.execute(
        update(MaintenanceRequest).where(MaintenanceRequest.id == uuid.UUID(request["id"])).values(**values)
    )
    await db.commit()


async def summary(actor: Actor) -> dict:
    response = await actor.get(URL)
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------- summary


async def test_only_unfinished_jobs_are_counted_and_submitted_ones_are_new(
    owner: Actor, db: AsyncSession
) -> None:
    setup = await a_unit(owner)
    for status in MaintenanceStatus:
        request = await make_request(owner, setup, title=f"Job {status.value}")
        await set_request(db, request, status=status)

    body = await summary(owner)

    assert body["open_count"] == 5
    assert body["new_count"] == 1
    assert {row["status"] for row in body["items"]} == {status.value for status in OPEN_STATUSES}


async def test_emergencies_then_overdue_then_urgent_then_oldest_routine(
    owner: Actor, db: AsyncSession
) -> None:
    setup = await a_unit(owner)
    now = datetime.now(UTC)
    # Created in the reverse of the expected order, so insertion order cannot pass by accident.
    for title, priority, overdue, age_days in [
        ("new routine", "routine", False, 1),
        ("old routine", "routine", False, 9),
        ("urgent", "urgent", False, 2),
        ("overdue routine", "routine", True, 3),
        ("emergency", "emergency", False, 0),
    ]:
        request = await make_request(owner, setup, title=title)
        # Set here because the API asks for a photo with urgent and emergency reports.
        await set_request(
            db,
            request,
            priority=MaintenancePriority(priority),
            is_overdue=overdue,
            created_at=now - timedelta(days=age_days),
        )

    body = await summary(owner)

    assert [row["title"] for row in body["items"]] == [
        "emergency",
        "overdue routine",
        "urgent",
        "old routine",
        "new routine",
    ]
    first = body["items"][0]
    assert first["unit_number"] == setup["unit"]["unit_number"]
    assert first["property_name"] == "Property A"
    assert first["is_overdue"] is False


async def test_five_rows_but_totals_count_everything(owner: Actor) -> None:
    setup = await a_unit(owner)
    for index in range(7):
        await make_request(owner, setup, title=f"Job {index}")

    body = await summary(owner)

    assert (len(body["items"]), body["open_count"], body["new_count"]) == (5, 7, 7)


async def test_another_organisation_sees_nothing(owner: Actor, other_owner: Actor) -> None:
    await make_request(owner, await a_unit(owner))

    assert await summary(other_owner) == {"open_count": 0, "new_count": 0, "items": []}


async def test_a_caretaker_sees_only_assigned_properties(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    assigned = await a_unit(owner, "Property A")
    elsewhere = await a_unit(owner, "Property B")
    await make_request(owner, assigned)
    await make_request(owner, elsewhere)
    caretaker, _, _ = await _caretaker(owner, client, db, [assigned["property"]["id"]])

    body = await summary(caretaker)

    assert body["open_count"] == 1
    assert body["items"][0]["property_name"] == "Property A"


async def test_a_caretaker_with_no_property_sees_nothing(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    await make_request(owner, await a_unit(owner))
    caretaker, _, _ = await _caretaker(owner, client, db)

    body = await summary(caretaker)

    assert body["open_count"] == 0
    assert body["items"] == []


async def test_an_owner_portal_user_is_refused(owner: Actor, client: AsyncClient, db: AsyncSession) -> None:
    portal_user, _, _ = await _caretaker(owner, client, db)
    await db.execute(
        update(User)
        .where(User.id == uuid.UUID(portal_user.user["id"]))
        .values(role=UserRole.OWNER_PORTAL_USER)
    )
    await db.commit()

    response = await portal_user.get(URL)

    assert response.status_code == 403


# ------------------------------------------------------------ caretaker alert


async def alerts_for(db: AsyncSession, actor: Actor) -> list[Notification]:
    rows = await db.scalars(
        select(Notification).where(
            Notification.user_id == uuid.UUID(actor.user["id"]),
            Notification.notification_type == NotificationType.MAINTENANCE_SUBMITTED,
        )
    )
    return list(rows)


async def test_the_assigned_caretaker_is_alerted_in_app_and_by_push(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    setup = await a_unit(owner)
    caretaker, _, _ = await _caretaker(owner, client, db, [setup["property"]["id"]])

    request = await make_request(owner, setup)

    rows = await alerts_for(db, caretaker)
    assert {row.channel for row in rows} == {NotificationChannel.IN_APP, NotificationChannel.PUSH}
    assert all(row.title == "New maintenance request" for row in rows)
    assert all(request["reference_code"] in row.body for row in rows)


async def test_a_caretaker_of_another_property_is_not_alerted(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    setup = await a_unit(owner, "Property A")
    elsewhere = await a_unit(owner, "Property B")
    caretaker, _, _ = await _caretaker(owner, client, db, [elsewhere["property"]["id"]])

    await make_request(owner, setup)

    assert await alerts_for(db, caretaker) == []


@pytest.mark.parametrize("switched_off", ["account", "assignment"])
async def test_a_caretaker_who_has_been_switched_off_is_not_alerted(
    switched_off: str, owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    setup = await a_unit(owner)
    caretaker, _, _ = await _caretaker(owner, client, db, [setup["property"]["id"]])
    user_id = uuid.UUID(caretaker.user["id"])
    if switched_off == "account":
        await db.execute(update(User).where(User.id == user_id).values(is_active=False))
    else:
        await db.execute(
            update(CaretakerAssignment).where(CaretakerAssignment.user_id == user_id).values(is_active=False)
        )
    await db.commit()

    await make_request(owner, setup)

    assert await alerts_for(db, caretaker) == []


async def test_a_caretaker_is_not_alerted_about_their_own_report(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    setup = await a_unit(owner)
    caretaker, _, _ = await _caretaker(owner, client, db, [setup["property"]["id"]])

    await make_request(caretaker, setup)

    assert await alerts_for(db, caretaker) == []


async def test_a_tenants_portal_report_reaches_the_caretaker(
    owner: Actor, client: AsyncClient, db: AsyncSession
) -> None:
    tenant_actor, setup = await setup_portal(owner, client, db)
    caretaker, _, _ = await _caretaker(owner, client, db, [setup["property"]["id"]])

    created = await tenant_actor.post(
        "/api/v1/portal/maintenance",
        json={"title": "No water", "description": "Taps dry since morning", "category": "plumbing"},
    )
    assert created.status_code == 201, created.text

    assert await alerts_for(db, caretaker)
