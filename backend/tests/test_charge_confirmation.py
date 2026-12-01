"""Applying a Paystack payment: exactly once, and only when Paystack agrees."""

import json
import uuid
from decimal import Decimal

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.access import AccessSource
from app.core.config import settings
from app.models.audit import AuditLog
from app.models.subscription import (
    Subscription,
    SubscriptionInvoice,
    SubscriptionInvoiceStatus,
)
from app.services import paystack_service, subscription_service
from app.services.subscription_service import Outcome
from tests.access_helpers import organisation
from tests.billing_helpers import pending_checkout, saved_card_org
from tests.conftest import Actor
from tests.test_paystack import SECRET_KEY, _sign


@pytest.fixture
def paystack(monkeypatch):
    """What Paystack would say when asked about a reference."""
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)
    answer: dict = {"status": "success", "amount": Decimal("2000.00"), "channel": "card"}

    async def verify(reference: str) -> paystack_service.ChargeResult:
        if "raises" in answer:
            raise answer["raises"]
        return paystack_service.ChargeResult(
            reference=reference,
            success=answer["status"] == "success",
            status=answer["status"],
            amount=answer["amount"],
            channel=answer["channel"],
            authorization={
                "authorization_code": "AUTH_new999",
                "last4": "1111",
                "brand": "visa",
                "reusable": answer["channel"] == "card",
            },
        )

    monkeypatch.setattr(paystack_service, "verify_transaction", verify)
    return answer


async def _deliver(client: AsyncClient, reference: str):
    body = json.dumps({"event": "charge.success", "data": {"reference": reference, "status": "success"}})
    return await client.post(
        "/api/v1/paystack/webhook",
        content=body.encode(),
        headers={"x-paystack-signature": _sign(body.encode()), "content-type": "application/json"},
    )


async def _reload(db, invoice: SubscriptionInvoice) -> tuple[SubscriptionInvoice, Subscription]:
    await db.refresh(invoice)
    subscription = await db.get(Subscription, invoice.subscription_id)
    await db.refresh(subscription)
    return invoice, subscription


async def test_a_confirmed_payment_is_applied_once(owner: Actor, client, db, paystack) -> None:
    invoice = await pending_checkout(db, owner)

    first = await _deliver(client, invoice.paystack_reference)
    paid_until = (await organisation(db, owner)).access_until
    again = await subscription_service.confirm_charge(db, invoice.paystack_reference)

    assert first.json()["detail"] == "Subscription invoice paid"
    assert again == Outcome.ALREADY_PAID
    organization = await organisation(db, owner)
    assert organization.access_source == AccessSource.PAYMENT
    assert organization.access_until == paid_until


async def test_an_unreachable_paystack_asks_for_the_notice_again(owner: Actor, client, db, paystack) -> None:
    invoice = await pending_checkout(db, owner)
    paystack["raises"] = paystack_service.PaystackUnreachable("timed out")

    refused = await _deliver(client, invoice.paystack_reference)

    assert refused.status_code == 503
    assert (await _reload(db, invoice))[0].status == SubscriptionInvoiceStatus.PENDING

    del paystack["raises"]
    delivered = await _deliver(client, invoice.paystack_reference)

    assert delivered.json()["detail"] == "Subscription invoice paid"
    assert (await _reload(db, invoice))[0].status == SubscriptionInvoiceStatus.PAID


async def test_a_smaller_payment_than_asked_is_not_applied(owner: Actor, client, db, paystack) -> None:
    invoice = await pending_checkout(db, owner)
    paystack["amount"] = Decimal("1999.00")

    response = await _deliver(client, invoice.paystack_reference)

    assert response.status_code == 200
    assert (await _reload(db, invoice))[0].status == SubscriptionInvoiceStatus.PENDING
    assert (await organisation(db, owner)).access_source == AccessSource.TRIAL
    row = await db.scalar(
        select(AuditLog).where(
            AuditLog.action == "subscription.short_payment",
            AuditLog.organization_id == invoice.organization_id,
        )
    )
    assert "1999" in row.summary


@pytest.mark.parametrize("status", ["abandoned", "ongoing", "pending", "processing", "queued"])
async def test_an_unfinished_payment_changes_nothing(owner: Actor, db, paystack, status) -> None:
    invoice = await pending_checkout(db, owner)
    paystack["status"] = status

    outcome = await subscription_service.confirm_charge(db, invoice.paystack_reference)

    assert outcome == Outcome.PENDING
    assert (await _reload(db, invoice))[0].status == SubscriptionInvoiceStatus.PENDING


async def test_a_declined_payment_is_marked_failed_once(owner: Actor, db, paystack) -> None:
    invoice = await pending_checkout(db, owner)
    paystack["status"] = "failed"

    for _ in range(2):
        outcome = await subscription_service.confirm_charge(db, invoice.paystack_reference)
        assert outcome == Outcome.DECLINED

    invoice, _subscription = await _reload(db, invoice)
    assert invoice.status == SubscriptionInvoiceStatus.FAILED
    assert invoice.attempts == 1


async def test_a_reference_nobody_knows(owner: Actor, db, paystack) -> None:
    assert await subscription_service.confirm_charge(db, "rentflow-sub-nothing") == Outcome.UNKNOWN

    invoice = await pending_checkout(db, owner)
    paystack["raises"] = paystack_service.PaystackUnknownReference("Transaction reference not found")
    assert await subscription_service.confirm_charge(db, invoice.paystack_reference) == Outcome.UNKNOWN


async def test_paying_by_mpesa_stops_card_charging(owner: Actor, db, paystack) -> None:
    subscription = await saved_card_org(db, owner)
    invoice = await pending_checkout(db, owner, subscription=subscription)
    paystack["channel"] = "mobile_money"

    assert await subscription_service.confirm_charge(db, invoice.paystack_reference) == Outcome.PAID

    _invoice, subscription = await _reload(db, invoice)
    assert subscription.paystack_authorization_code is None
    assert (subscription.card_last4, subscription.card_brand) == (None, None)


async def test_paying_by_card_saves_it_even_without_the_webhook_body(owner: Actor, db, paystack) -> None:
    invoice = await pending_checkout(db, owner)

    await subscription_service.confirm_charge(db, invoice.paystack_reference)

    _invoice, subscription = await _reload(db, invoice)
    assert (subscription.paystack_authorization_code, subscription.card_last4) == ("AUTH_new999", "1111")


# ----------------------------------------------------------------- reading Paystack


@pytest.mark.parametrize(
    ("status_code", "body", "error"),
    [
        (400, {"status": False, "message": "Transaction reference not found."}, "PaystackUnknownReference"),
        (502, {"status": False, "message": "Bad gateway"}, "PaystackUnreachable"),
        (400, {"status": False, "message": "Invalid key"}, "PaystackError"),
    ],
)
async def test_what_paystack_answers_is_told_apart(monkeypatch, status_code, body, error) -> None:
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)

    async def answer(self, url, **kwargs):
        return httpx.Response(status_code, json=body)

    monkeypatch.setattr(httpx.AsyncClient, "get", answer)

    with pytest.raises(paystack_service.PaystackError) as caught:
        await paystack_service.verify_transaction(f"ref-{uuid.uuid4().hex}")

    assert type(caught.value).__name__ == error


async def test_a_network_failure_counts_as_unreachable(monkeypatch) -> None:
    monkeypatch.setattr(settings, "PAYSTACK_SECRET_KEY", SECRET_KEY)

    async def fail(self, url, **kwargs):
        raise httpx.ConnectTimeout("no answer")

    monkeypatch.setattr(httpx.AsyncClient, "get", fail)

    with pytest.raises(paystack_service.PaystackUnreachable):
        await paystack_service.verify_transaction("ref")
