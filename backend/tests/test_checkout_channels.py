"""Checkout: card or M-PESA, and a price that includes extra units."""

import uuid
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.access import today_nairobi
from app.core.config import settings
from app.core.plans import PLAN_PRICES, PlanPrice
from app.models.organization import SubscriptionPlan
from app.models.subscription import BillingInterval, SubscriptionInvoice
from app.models.user import User
from app.services import paystack_service, subscription_service
from app.services.subscription_service import DirectPaymentInput
from tests.access_helpers import organisation
from tests.billing_helpers import saved_card_org
from tests.conftest import Actor, make_platform_staff
from tests.test_paystack import SECRET_KEY
from tests.test_quotes import _property_with_units


@pytest.fixture
def asked(monkeypatch) -> list[dict]:
    """What would have been sent to Paystack, without sending it."""
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)
    calls: list[dict] = []

    async def fake(**kwargs) -> paystack_service.InitializeResult:
        calls.append(kwargs)
        return paystack_service.InitializeResult(
            reference=kwargs["reference"],
            authorization_url="https://checkout.paystack.com/abc123",
            access_code="abc123",
        )

    monkeypatch.setattr(paystack_service, "_initialize", fake)
    return calls


async def _checkout(owner: Actor, plan: str, interval: str = "monthly"):
    return await owner.post(
        "/api/v1/billing/subscription/checkout", json={"plan": plan, "interval": interval}
    )


async def _invoice(db, owner: Actor) -> SubscriptionInvoice:
    return await db.scalar(
        select(SubscriptionInvoice)
        .options(selectinload(SubscriptionInvoice.subscription))
        .where(SubscriptionInvoice.organization_id == uuid.UUID(owner.user["organization_id"]))
        .execution_options(populate_existing=True)
    )


@pytest.mark.parametrize(
    ("amount", "channels"),
    [
        ("2000", ["card", "mobile_money"]),
        ("150000", ["card", "mobile_money"]),
        ("150001", ["card"]),
    ],
)
def test_mpesa_is_offered_up_to_its_limit(amount, channels) -> None:
    assert paystack_service.channels_for(Decimal(amount)) == channels


async def test_checkout_asks_for_the_plan_and_the_extra_units(owner: Actor, db, asked) -> None:
    await _property_with_units(owner, 13)

    response = await _checkout(owner, "starter")

    assert response.status_code == 200, response.text
    assert Decimal(response.json()["amount"]) == Decimal("1110")
    assert response.json()["extra_units"] == 3
    assert asked[0]["amount"] == Decimal("1110")
    assert asked[0]["channels"] == ["card", "mobile_money"]
    assert (await _invoice(db, owner)).amount == Decimal("1110")


async def test_an_amount_over_the_mpesa_limit_is_card_only(owner: Actor, asked, monkeypatch) -> None:
    # No published plan costs more than M-PESA allows, so make one that does.
    monkeypatch.setitem(
        PLAN_PRICES,
        SubscriptionPlan.BUSINESS,
        PlanPrice(Decimal("20000.00"), Decimal("200000.00"), 250, Decimal("25.00")),
    )

    response = await _checkout(owner, "business", "annual")

    assert response.status_code == 200, response.text
    assert asked[0]["channels"] == ["card"]


async def test_the_subscription_keeps_the_plan_price_not_this_total(owner: Actor, db, asked) -> None:
    """Extras are counted afresh at each renewal."""
    await _property_with_units(owner, 13)
    await _checkout(owner, "starter")
    invoice = await _invoice(db, owner)

    await subscription_service.mark_paid(db, invoice, paid_at=None)
    await db.commit()

    assert invoice.amount == Decimal("1110")
    assert invoice.subscription.amount == Decimal("900")


async def test_the_price_for_each_plan_is_shown_before_paying(owner: Actor) -> None:
    await _property_with_units(owner, 13)

    response = await owner.get("/api/v1/billing/quotes")

    assert response.status_code == 200, response.text
    rows = {row["plan"]: row for row in response.json()}
    starter = rows["starter"]
    assert (starter["units"], starter["included"], starter["extra_units"]) == (13, 10, 3)
    assert Decimal(starter["extra_unit_monthly"]) == Decimal("70")
    assert Decimal(starter["monthly"]["extra_cost"]) == Decimal("210")
    assert Decimal(starter["monthly"]["total"]) == Decimal("1110")
    assert Decimal(starter["annual"]["total"]) == Decimal("11100")
    assert rows["professional"]["extra_units"] == 0


async def test_quotes_need_a_sign_in(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/billing/quotes")).status_code in (401, 403)


async def test_the_subscription_says_whether_it_renews_by_itself(owner: Actor, db) -> None:
    subscription = await saved_card_org(db, owner)

    body = (await owner.get("/api/v1/billing/subscription")).json()
    assert body["auto_renews"] is True

    subscription.paystack_authorization_code = None  # paid by M-PESA
    await db.commit()

    body = (await owner.get("/api/v1/billing/subscription")).json()
    assert body["auto_renews"] is False


# ---------------------------------------------------------------- history


async def test_the_customers_history_shows_payments_made_directly(
    owner: Actor, other_owner: Actor, db
) -> None:
    await make_platform_staff(db, other_owner)
    staff = await db.get(User, uuid.UUID(other_owner.user["id"]))
    organization = await organisation(db, owner)
    reference = f"QK{uuid.uuid4().hex[:8].upper()}"
    payment = DirectPaymentInput(
        plan=SubscriptionPlan.STARTER,
        interval=BillingInterval.MONTHLY,
        months=1,
        amount=Decimal("2000.00"),
        method="mpesa",
        reference=reference,
        received_on=today_nairobi(),
    )
    invoice = await subscription_service.record_direct_payment(db, organization, staff, payment)

    rows = (await owner.get("/api/v1/billing/subscription/invoices")).json()
    row = next(r for r in rows if r["id"] == str(invoice.id))
    assert (row["source"], row["method"], row["external_reference"], row["status"]) == (
        "direct",
        "mpesa",
        reference,
        "paid",
    )
    assert row["failure_reason"] is None

    await subscription_service.void_direct_payment(db, organization, staff, invoice.id, "Wrong customer")
    rows = (await owner.get("/api/v1/billing/subscription/invoices")).json()
    row = next(r for r in rows if r["id"] == str(invoice.id))
    assert row["status"] == "void"
    assert "void_reason" not in row  # the staff's note is not for the customer
    assert "recorded_by_id" not in row
