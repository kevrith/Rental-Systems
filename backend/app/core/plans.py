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
    SubscriptionPlan.STARTER: PlanPrice(Decimal("900.00"), Decimal("9000.00"), 10, Decimal("70.00")),
    SubscriptionPlan.PROFESSIONAL: PlanPrice(Decimal("3500.00"), Decimal("35000.00"), 100, Decimal("40.00")),
    SubscriptionPlan.BUSINESS: PlanPrice(Decimal("7500.00"), Decimal("75000.00"), 250, Decimal("25.00")),
}

# Annual billing charges each extra unit for ten months, like the plan itself.
ANNUAL_MONTHS_CHARGED = 10

SELF_SERVE_PLANS = tuple(PLAN_PRICES)

# Extra storage adds this much to an organisation's document limit.
STORAGE_ADDON_GB = 50


@dataclass(frozen=True, slots=True)
class Addon:
    key: str
    name: str
    monthly: Decimal
    # Plans that already include it; switching it on for one of them is refused.
    included_on: frozenset[SubscriptionPlan]


# Mirrors `ADD_ONS` in `frontend/src/features/marketing/plans.ts`. Nothing here
# locks a feature: an add-on is recorded and billed, except extra storage, which
# raises the storage limit. There is deliberately no SMS bundle, because no SMS
# allowance is counted anywhere for it to add to.
ADDONS: dict[str, Addon] = {
    addon.key: addon
    for addon in (
        Addon(
            "etims",
            "eTIMS compliance module",
            Decimal("300"),
            frozenset({SubscriptionPlan.PROFESSIONAL, SubscriptionPlan.BUSINESS}),
        ),
        Addon("analytics", "Advanced analytics", Decimal("800"), frozenset()),
        Addon("vacancy_portal", "Vacancy marketing portal", Decimal("300"), frozenset()),
        Addon("open_api", "Open API access", Decimal("1000"), frozenset({SubscriptionPlan.BUSINESS})),
        Addon("extra_storage", "Extra document storage (50GB)", Decimal("200"), frozenset()),
    )
}


def addon_cost(monthly: Decimal, *, annual: bool) -> Decimal:
    """One billing period of an add-on: annual charges ten months, like the plans."""
    return monthly * ANNUAL_MONTHS_CHARGED if annual else monthly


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
