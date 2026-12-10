"""Add-ons: what staff can switch on for an organisation, and what it adds to the bill."""

import re
import uuid
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.access import today_nairobi
from app.core.plans import ADDONS, addon_cost
from app.core.rls import ORG_SCOPED_TABLES
from app.models.audit import AuditLog
from app.models.organization import Organization, SubscriptionPlan
from app.models.organization_addon import OrganizationAddon
from app.services import addon_service
from tests.access_helpers import organisation
from tests.conftest import Actor, make_platform_staff
from tests.test_document_vault_storage_limit import _request_upload, _upload_and_confirm


def test_the_catalogue_matches_the_pricing_page() -> None:
    assert {key: addon.monthly for key, addon in ADDONS.items()} == {
        "etims": Decimal("300"),
        "analytics": Decimal("800"),
        "vacancy_portal": Decimal("300"),
        "open_api": Decimal("1000"),
        "extra_storage": Decimal("200"),
    }
    assert ADDONS["etims"].included_on == {SubscriptionPlan.PROFESSIONAL, SubscriptionPlan.BUSINESS}
    assert ADDONS["open_api"].included_on == {SubscriptionPlan.BUSINESS}
    assert not any("sms" in key for key in ADDONS)


PRICING_PAGE = Path(__file__).parents[2] / "frontend/src/features/marketing/plans.ts"


def test_the_pricing_page_shows_the_prices_that_are_charged() -> None:
    """A customer must be charged what the page showed them."""
    listed = {
        name: Decimal(price.replace(",", ""))
        for name, price in re.findall(
            r"name: '([^']+)',\s*price: 'KES ([\d,]+) / month'", PRICING_PAGE.read_text()
        )
    }

    assert len(listed) == len(ADDONS)
    for name, price in listed.items():
        match = next(addon for addon in ADDONS.values() if addon.name.startswith(name))
        assert match.monthly == price, f"{name}: page says {price}, charged {match.monthly}"


def test_annual_add_ons_cost_ten_months() -> None:
    assert addon_cost(Decimal("800"), annual=True) == Decimal("8000")
    assert addon_cost(Decimal("800"), annual=False) == Decimal("800")


def test_the_table_is_covered_by_row_level_security() -> None:
    assert "organization_addons" in ORG_SCOPED_TABLES


async def test_only_one_active_row_per_add_on(owner: Actor, db) -> None:
    organization = await organisation(db, owner)

    def row(ended_on: date | None) -> OrganizationAddon:
        return OrganizationAddon(
            organization_id=organization.id,
            addon="analytics",
            monthly_price=Decimal("800"),
            started_on=date(2026, 12, 1),
            ended_on=ended_on,
        )

    db.add_all([row(date(2026, 12, 5)), row(None)])
    await db.flush()  # an ended row and an active row can sit together

    db.add(row(None))
    with pytest.raises(IntegrityError):
        await db.flush()
    await db.rollback()


# ------------------------------------------------------- staff and the service


@pytest.fixture
async def staff(db, other_owner: Actor) -> Actor:
    await make_platform_staff(db, other_owner)
    return other_owner


def _url(owner: Actor, suffix: str = "") -> str:
    return f"/api/v1/internal/organizations/{owner.user['organization_id']}/addons{suffix}"


async def _start(staff: Actor, owner: Actor, key: str):
    return await staff.post(_url(owner, f"/{key}/start"))


async def _end(staff: Actor, owner: Actor, key: str):
    return await staff.post(_url(owner, f"/{key}/end"))


def _row(rows: list[dict], key: str) -> dict:
    return next(row for row in rows if row["key"] == key)


async def test_staff_can_switch_an_add_on_on_and_off(staff: Actor, owner: Actor) -> None:
    listed = (await staff.get(_url(owner))).json()
    assert [row["key"] for row in listed] == list(ADDONS)
    assert not _row(listed, "analytics")["active"]

    started = await _start(staff, owner, "analytics")
    assert started.status_code == 200, started.text
    row = _row(started.json(), "analytics")
    assert row["active"] is True
    assert Decimal(row["monthly"]) == Decimal("800")
    assert row["started_on"] == today_nairobi().isoformat()
    assert row["added_by_name"] == staff.user["full_name"]

    ended = await _end(staff, owner, "analytics")
    assert ended.status_code == 200, ended.text
    assert _row(ended.json(), "analytics")["active"] is False


async def test_an_add_on_can_be_switched_on_again_after_it_ended(staff: Actor, owner: Actor) -> None:
    await _start(staff, owner, "analytics")
    await _end(staff, owner, "analytics")

    again = await _start(staff, owner, "analytics")

    assert again.status_code == 200, again.text
    assert _row(again.json(), "analytics")["active"] is True


async def test_an_included_add_on_is_refused(staff: Actor, owner: Actor, db) -> None:
    organization = await organisation(db, owner)
    organization.subscription_plan = SubscriptionPlan.PROFESSIONAL
    await db.commit()

    response = await _start(staff, owner, "etims")

    assert response.status_code == 409
    assert response.json()["detail"] == "Already included in this customer's plan"
    listed = (await staff.get(_url(owner))).json()
    assert _row(listed, "etims")["included"] is True


async def test_switching_on_twice_is_refused(staff: Actor, owner: Actor) -> None:
    await _start(staff, owner, "analytics")

    second = await _start(staff, owner, "analytics")

    assert second.status_code == 409
    assert second.json()["detail"] == "Already switched on"


async def test_an_unknown_add_on_is_404(staff: Actor, owner: Actor) -> None:
    assert (await _start(staff, owner, "sms_bundle")).status_code == 404
    assert (await _end(staff, owner, "sms_bundle")).status_code == 404


async def test_ending_what_is_off_is_refused(staff: Actor, owner: Actor) -> None:
    response = await _end(staff, owner, "analytics")

    assert response.status_code == 409
    assert response.json()["detail"] == "Not switched on"


async def test_only_platform_staff_may_use_the_endpoints(owner: Actor, other_owner: Actor) -> None:
    assert (await other_owner.get(_url(owner))).status_code == 403
    assert (await other_owner.post(_url(owner, "/analytics/start"))).status_code == 403
    assert (await other_owner.post(_url(owner, "/analytics/end"))).status_code == 403


async def test_a_price_change_does_not_touch_an_active_add_on(
    staff: Actor, owner: Actor, monkeypatch
) -> None:
    await _start(staff, owner, "analytics")
    monkeypatch.setitem(ADDONS, "analytics", replace(ADDONS["analytics"], monthly=Decimal("900")))

    listed = (await staff.get(_url(owner))).json()

    assert Decimal(_row(listed, "analytics")["monthly"]) == Decimal("800")


async def test_every_switch_is_audited(staff: Actor, owner: Actor, db) -> None:
    await _start(staff, owner, "analytics")
    await _end(staff, owner, "analytics")

    rows = (
        await db.scalars(
            select(AuditLog).where(
                AuditLog.organization_id == uuid.UUID(owner.user["organization_id"]),
                AuditLog.action.in_(["organization.addon_started", "organization.addon_ended"]),
            )
        )
    ).all()

    assert sorted(row.action for row in rows) == ["organization.addon_ended", "organization.addon_started"]
    assert {str(row.user_id) for row in rows} == {staff.user["id"]}


async def test_renewal_cost_skips_add_ons_the_plan_includes(staff: Actor, owner: Actor, db) -> None:
    organization_id = uuid.UUID(owner.user["organization_id"])
    await _start(staff, owner, "etims")
    await _start(staff, owner, "analytics")

    starter = await addon_service.renewal_cost(db, organization_id, SubscriptionPlan.STARTER, annual=False)
    professional = await addon_service.renewal_cost(
        db, organization_id, SubscriptionPlan.PROFESSIONAL, annual=False
    )
    annual = await addon_service.renewal_cost(db, organization_id, SubscriptionPlan.STARTER, annual=True)

    assert starter == Decimal("1100")  # etims 300 + analytics 800
    assert professional == Decimal("800")  # etims is part of Professional already
    assert annual == Decimal("11000")


async def test_extra_storage_counts_fifty_gb_per_active_add_on(staff: Actor, owner: Actor, db) -> None:
    organization_id = uuid.UUID(owner.user["organization_id"])
    assert await addon_service.extra_storage_gb(db, organization_id) == 0

    await _start(staff, owner, "extra_storage")
    assert await addon_service.extra_storage_gb(db, organization_id) == 50

    await _end(staff, owner, "extra_storage")
    assert await addon_service.extra_storage_gb(db, organization_id) == 0


async def test_a_lost_race_is_a_409_not_a_second_row(staff: Actor, owner: Actor, db, monkeypatch) -> None:
    """Two requests pass the "already on?" check together; the unique index lets one in."""
    await _start(staff, owner, "analytics")
    real = addon_service._active_rows
    calls = {"n": 0}

    async def blind_first_time(db_, organization_id):
        calls["n"] += 1
        return {} if calls["n"] == 1 else await real(db_, organization_id)

    monkeypatch.setattr(addon_service, "_active_rows", blind_first_time)

    response = await _start(staff, owner, "analytics")

    assert response.status_code == 409
    assert response.json()["detail"] == "Already switched on"
    active = await db.scalar(
        select(func.count())
        .select_from(OrganizationAddon)
        .where(
            OrganizationAddon.organization_id == uuid.UUID(owner.user["organization_id"]),
            OrganizationAddon.ended_on.is_(None),
        )
    )
    assert active == 1


# ------------------------------------------------------------- extra storage


async def _limit_to(db, owner: Actor, size_bytes: int) -> None:
    organization = await db.get(Organization, uuid.UUID(owner.user["organization_id"]))
    organization.storage_limit_bytes = size_bytes
    await db.commit()


async def test_an_active_storage_add_on_lets_an_upload_through(staff: Actor, owner: Actor, db) -> None:
    await _limit_to(db, owner, 1000)
    assert (await _request_upload(owner, 2000)).status_code == 413

    await _start(staff, owner, "extra_storage")

    assert (await _request_upload(owner, 2000)).status_code == 201
    usage = (await owner.get("/api/v1/vault/usage")).json()
    assert usage["limit_bytes"] == 1000 + 50 * 1024 * 1024 * 1024


async def test_ending_storage_keeps_files_and_refuses_only_new_uploads(
    staff: Actor, owner: Actor, client, db
) -> None:
    await _limit_to(db, owner, 1000)
    await _start(staff, owner, "extra_storage")
    stored = await _upload_and_confirm(owner, client, 5000, "big.pdf")
    assert stored.status_code == 200, stored.text

    await _end(staff, owner, "extra_storage")

    usage = (await owner.get("/api/v1/vault/usage")).json()
    assert usage["limit_bytes"] == 1000
    assert usage["total_bytes"] == 5000  # nothing was deleted
    assert (await _request_upload(owner, 100)).status_code == 413


# ------------------------------------------------------------ the customer's view


async def test_the_customer_sees_active_add_ons_and_the_total(staff: Actor, owner: Actor) -> None:
    await _start(staff, owner, "analytics")
    await _start(staff, owner, "vacancy_portal")

    response = await owner.get("/api/v1/billing/addons")

    assert response.status_code == 200, response.text
    body = response.json()
    assert sorted(item["key"] for item in body["items"]) == ["analytics", "vacancy_portal"]
    assert Decimal(body["monthly_total"]) == Decimal("1100")
    analytics = next(item for item in body["items"] if item["key"] == "analytics")
    assert analytics["name"] == "Advanced analytics"
    assert Decimal(analytics["monthly"]) == Decimal("800")
    assert analytics["started_on"] == today_nairobi().isoformat()


async def test_the_customer_sees_nothing_when_there_are_no_add_ons(owner: Actor) -> None:
    body = (await owner.get("/api/v1/billing/addons")).json()

    assert body == {"items": [], "monthly_total": "0"}


async def test_included_add_ons_are_not_listed_to_the_customer(staff: Actor, owner: Actor, db) -> None:
    await _start(staff, owner, "etims")  # Starter does not include it
    organization = await organisation(db, owner)
    organization.subscription_plan = SubscriptionPlan.PROFESSIONAL  # now it does
    await db.commit()

    body = (await owner.get("/api/v1/billing/addons")).json()

    assert body["items"] == []
    assert Decimal(body["monthly_total"]) == 0


async def test_someone_signed_out_cannot_see_add_ons(client) -> None:
    assert (await client.get("/api/v1/billing/addons")).status_code in (401, 403)
