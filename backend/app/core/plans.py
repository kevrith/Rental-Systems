"""The price list RentFlow charges its own customers.

Mirrors `frontend/src/features/marketing/plans.ts`, which is what the pricing
page advertises. The two must agree — an organisation charged something other
than the price it was shown is a support ticket at best — so the ids here are
the `SubscriptionPlan` enum values and the amounts are the same KES figures.

ENTERPRISE is deliberately absent: it is quoted per deal, not self-served, so
there is no amount to charge automatically.
"""

from dataclasses import dataclass
from decimal import Decimal

from app.models.organization import SubscriptionPlan


@dataclass(frozen=True, slots=True)
class PlanPrice:
    monthly: Decimal
    annual: Decimal
    included_units: int
    extra_unit_monthly: Decimal


# Annual is ten months' money for twelve months' service — the "two months free"
# the pricing page promises.
PLAN_PRICES: dict[SubscriptionPlan, PlanPrice] = {
    SubscriptionPlan.STARTER: PlanPrice(Decimal("2000.00"), Decimal("20000.00"), 10, Decimal("150.00")),
    SubscriptionPlan.PROFESSIONAL: PlanPrice(Decimal("8000.00"), Decimal("80000.00"), 50, Decimal("120.00")),
    SubscriptionPlan.BUSINESS: PlanPrice(Decimal("20000.00"), Decimal("200000.00"), 200, Decimal("100.00")),
}

# Annual billing charges each extra unit for ten months, like the plan itself.
ANNUAL_MONTHS_CHARGED = 10

SELF_SERVE_PLANS = tuple(PLAN_PRICES)


def price_for(plan: SubscriptionPlan, *, annual: bool) -> Decimal:
    """What one billing period of `plan` costs.

    Raises for TRIAL and ENTERPRISE: neither has a price anything may charge
    against, and defaulting to zero would silently give away a paid plan.
    """
    price = PLAN_PRICES.get(plan)
    if price is None:
        raise ValueError(f"{plan.value} has no self-serve price")
    return price.annual if annual else price.monthly


@dataclass(frozen=True, slots=True)
class Quote:
    """One billing period of a plan for an account with a given number of units."""

    plan: SubscriptionPlan
    annual: bool
    base: Decimal
    units: int
    included: int
    extra_units: int
    extra_cost: Decimal
    total: Decimal


def quote(plan: SubscriptionPlan, *, annual: bool, units: int) -> Quote:
    """The price shown and charged. Raises for the same plans as `price_for`."""
    base = price_for(plan, annual=annual)
    price = PLAN_PRICES[plan]
    extra_units = max(0, units - price.included_units)
    months = ANNUAL_MONTHS_CHARGED if annual else 1
    extra_cost = price.extra_unit_monthly * extra_units * months
    return Quote(
        plan=plan,
        annual=annual,
        base=base,
        units=units,
        included=price.included_units,
        extra_units=extra_units,
        extra_cost=extra_cost,
        total=base + extra_cost,
    )
