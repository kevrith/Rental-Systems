"""What a plan costs for the units an account actually has.

The included units and the price of each extra one are what the pricing page
advertises; charging anything else is a charge nobody agreed to.
"""

import uuid
from decimal import Decimal

import pytest

from app.core.plans import PLAN_PRICES, quote
from app.models.organization import SubscriptionPlan
from app.services.unit_count_service import billable_units
from tests.conftest import Actor

STARTER = SubscriptionPlan.STARTER
PROFESSIONAL = SubscriptionPlan.PROFESSIONAL
BUSINESS = SubscriptionPlan.BUSINESS


def test_the_included_units_match_the_published_pricing_page() -> None:
    assert (PLAN_PRICES[STARTER].included_units, PLAN_PRICES[STARTER].extra_unit_monthly) == (10, 150)
    assert (PLAN_PRICES[PROFESSIONAL].included_units, PLAN_PRICES[PROFESSIONAL].extra_unit_monthly) == (
        50,
        120,
    )
    assert (PLAN_PRICES[BUSINESS].included_units, PLAN_PRICES[BUSINESS].extra_unit_monthly) == (200, 100)


@pytest.mark.parametrize(
    ("plan", "annual", "units", "extra", "total"),
    [
        (STARTER, False, 0, 0, "2000"),
        (STARTER, False, 10, 0, "2000"),
        (STARTER, False, 13, 3, "2450"),
        # Annual charges each extra for ten months, like the plan itself.
        (STARTER, True, 13, 3, "24500"),
        (PROFESSIONAL, False, 51, 1, "8120"),
        (BUSINESS, False, 200, 0, "20000"),
        (BUSINESS, True, 210, 10, "210000"),
    ],
)
def test_quote(plan, annual, units, extra, total) -> None:
    result = quote(plan, annual=annual, units=units)

    assert result.extra_units == extra
    assert result.total == Decimal(total)
    assert result.total == result.base + result.extra_cost


def test_plans_without_a_price_cannot_be_quoted() -> None:
    for plan in (SubscriptionPlan.TRIAL, SubscriptionPlan.ENTERPRISE):
        with pytest.raises(ValueError):
            quote(plan, annual=False, units=5)


async def _property_with_units(owner: Actor, count: int) -> list[dict]:
    prop = (
        await owner.post(
            "/api/v1/properties",
            json={"name": "Count Court", "property_type": "residential", "address": "Nairobi"},
        )
    ).json()
    response = await owner.post(
        "/api/v1/units/bulk",
        json={
            "property_id": prop["id"],
            "count": count,
            "name_prefix": "CC-",
            "start_number": 1,
            "monthly_rent": "10000.00",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["units"]


async def test_archived_and_sample_units_are_not_counted(owner: Actor, db) -> None:
    organization_id = uuid.UUID(owner.user["organization_id"])
    loaded = await owner.post("/api/v1/organizations/demo-data")
    assert loaded.status_code == 201, loaded.text
    assert await billable_units(db, organization_id) == 0

    units = await _property_with_units(owner, 3)
    assert await billable_units(db, organization_id) == 3

    archived = await owner.delete(f"/api/v1/units/{units[0]['id']}")
    assert archived.status_code in (200, 204), archived.text
    assert await billable_units(db, organization_id) == 2
