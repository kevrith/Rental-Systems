"""Renewing a card: what is charged, and never twice."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.core.access import AccessSource, today_nairobi
from app.models.organization import SubscriptionPlan
from app.models.organization_addon import OrganizationAddon
from app.models.subscription import (
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
    SubscriptionStatus,
)
from app.services import paystack_service, subscription_service
from tests.access_helpers import set_access
from tests.billing_helpers import saved_card_org, switch_on
from tests.conftest import Actor
from tests.test_quotes import _property_with_units


class FakePaystack:
    """Records charges; answers `verify` with whatever the test sets."""

    def __init__(self) -> None:
        self.charges: list[tuple[str, Decimal]] = []
        self.charge_answer: str | Exception = "success"
        self.verify_answer: str | Exception = "success"

    async def charge(self, **kwargs) -> paystack_service.ChargeResult:
        self.charges.append((kwargs["reference"], kwargs["amount"]))
        if isinstance(self.charge_answer, Exception):
            raise self.charge_answer
        return self._result(kwargs["reference"], self.charge_answer, kwargs["amount"])

    async def verify(self, reference: str) -> paystack_service.ChargeResult:
        if isinstance(self.verify_answer, Exception):
            raise self.verify_answer
        amount = next(amount for sent, amount in self.charges if sent == reference)
        return self._result(reference, self.verify_answer, amount)

    @staticmethod
    def _result(reference: str, status: str, amount: Decimal) -> paystack_service.ChargeResult:
        return paystack_service.ChargeResult(
            reference=reference,
            success=status == "success",
            status=status,
            amount=amount,
            channel="card",
        )


@pytest.fixture
def paystack(monkeypatch) -> FakePaystack:
    fake = FakePaystack()
    monkeypatch.setattr(paystack_service, "charge_authorization", fake.charge)
    monkeypatch.setattr(paystack_service, "verify_transaction", fake.verify)
    return fake


async def _renew(db, subscription) -> str:
    outcome = await subscription_service.charge_due_subscription(db, subscription, today_nairobi())
    await db.commit()
    return outcome


async def _renewal_invoices(db, subscription) -> list[SubscriptionInvoice]:
    rows = await db.scalars(
        select(SubscriptionInvoice)
        .where(
            SubscriptionInvoice.subscription_id == subscription.id,
            SubscriptionInvoice.reference_code != "SUB-FIRST",
        )
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def _noticed(db, subscription, amount: str) -> None:
    subscription.renewal_noticed_for = subscription.next_billing_date
    subscription.renewal_noticed_amount = Decimal(amount)
    await db.commit()


async def test_a_payer_who_was_told_is_charged_the_extras(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await _property_with_units(owner, 13)
    await _noticed(db, subscription, "1110.00")

    assert await _renew(db, subscription) == "charged"

    assert [amount for _, amount in paystack.charges] == [Decimal("1110.00")]
    assert subscription.amount == Decimal("900.00")


async def test_a_payer_who_was_not_told_is_charged_the_plan_price(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await _property_with_units(owner, 13)

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("900.00")]


async def test_a_retry_keeps_the_amount(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await _property_with_units(owner, 12)
    await _noticed(db, subscription, "1040.00")
    paystack.charge_answer = paystack_service.PaystackError("Declined")
    assert await _renew(db, subscription) == "failed"
    await _property_with_units(owner, 3)  # more units after the first try

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("1040.00")] * 2


async def test_a_told_payer_is_charged_the_add_ons(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await switch_on(db, subscription.organization_id, "analytics")
    await _noticed(db, subscription, "1700.00")

    assert await _renew(db, subscription) == "charged"

    assert [amount for _, amount in paystack.charges] == [Decimal("1700.00")]
    assert subscription.amount == Decimal("900.00")


async def test_an_untold_payer_is_charged_the_plan_price_only(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await switch_on(db, subscription.organization_id, "analytics")

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("900.00")]


async def test_an_add_on_switched_on_after_the_notice_waits(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await _noticed(db, subscription, "900.00")
    await switch_on(db, subscription.organization_id, "analytics")

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("900.00")]


async def test_an_add_on_switched_off_after_the_notice_lowers_the_charge(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await switch_on(db, subscription.organization_id, "analytics")
    await _noticed(db, subscription, "1700.00")
    await db.execute(
        update(OrganizationAddon)
        .where(OrganizationAddon.organization_id == subscription.organization_id)
        .values(ended_on=today_nairobi())
    )
    await db.commit()

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("900.00")]


async def test_an_add_on_the_plan_now_includes_is_not_charged(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await switch_on(db, subscription.organization_id, "etims")
    await _noticed(db, subscription, "1200.00")
    # Upgraded to Professional after the notice: eTIMS comes with the plan.
    subscription.plan = SubscriptionPlan.PROFESSIONAL
    subscription.amount = Decimal("3500.00")
    await db.commit()

    await _renew(db, subscription)

    assert [amount for _, amount in paystack.charges] == [Decimal("3500.00")]


@pytest.mark.parametrize("answer", ["pending", "unreachable"])
async def test_an_unresolved_charge_is_not_sent_twice(owner: Actor, db, paystack, answer) -> None:
    subscription = await saved_card_org(db, owner)
    paystack.charge_answer = (
        "pending" if answer == "pending" else paystack_service.PaystackUnreachable("timed out")
    )
    paystack.verify_answer = "pending"

    assert await _renew(db, subscription) == "waiting"
    assert await _renew(db, subscription) == "waiting"

    assert len(paystack.charges) == 1
    assert subscription.failed_attempts == 0
    [invoice] = await _renewal_invoices(db, subscription)
    assert invoice.status == SubscriptionInvoiceStatus.PENDING

    paystack.verify_answer = "success"
    assert await _renew(db, subscription) == "charged"
    assert len(paystack.charges) == 1


async def test_a_charge_that_never_arrived_is_sent_again(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    paystack.charge_answer = paystack_service.PaystackUnreachable("timed out")
    await _renew(db, subscription)
    paystack.verify_answer = paystack_service.PaystackUnknownReference("Transaction reference not found")
    paystack.charge_answer = "success"

    assert await _renew(db, subscription) == "charged"

    assert len(paystack.charges) == 2


async def test_a_gift_made_after_the_list_was_read_is_not_charged(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    await set_access(db, owner, AccessSource.GIFT, None, 14)

    assert await _renew(db, subscription) == "skipped"

    subscription.status = SubscriptionStatus.CANCELLED
    await set_access(db, owner, AccessSource.PAYMENT, today_nairobi(), 0)
    assert await _renew(db, subscription) == "skipped"
    assert paystack.charges == []


async def test_only_a_saved_card_is_due_for_renewal(owner: Actor, db) -> None:
    subscription = await saved_card_org(db, owner)
    due = await subscription_service.due_for_renewal(db, today_nairobi() + timedelta(1))
    assert subscription.id in {row.id for row in due}

    subscription.paystack_authorization_code = None  # paid by M-PESA
    await db.commit()

    due = await subscription_service.due_for_renewal(db, today_nairobi() + timedelta(1))
    assert subscription.id not in {row.id for row in due}
    assert uuid.UUID(owner.user["organization_id"]) == subscription.organization_id
