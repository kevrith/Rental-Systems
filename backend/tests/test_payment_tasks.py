"""The nightly re-check of checkouts, and the warnings before money is due."""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from app.core.access import AccessSource, today_nairobi
from app.core.config import settings
from app.models.notification import DeliveryStatus, NotificationChannel
from app.models.subscription import BillingInterval, SubscriptionInvoiceStatus, SubscriptionStatus
from app.services import notification_service, paystack_service
from app.tasks import scheduled
from app.tasks.celery_app import celery_app
from tests.access_helpers import organisation, set_access
from tests.billing_helpers import pending_checkout, saved_card_org, switch_on
from tests.conftest import Actor
from tests.test_quotes import _property_with_units


async def _run(task, db, monkeypatch) -> None:
    captured: list = []
    monkeypatch.setattr(scheduled, "run_async", lambda work: captured.append(work) or {})
    task.run.__wrapped__()
    await captured[0](db)
    await db.commit()


@pytest.fixture
def paystack(monkeypatch) -> dict:
    answer = {"status": "success"}

    async def verify(reference: str) -> paystack_service.ChargeResult:
        return paystack_service.ChargeResult(
            reference=reference,
            success=answer["status"] == "success",
            status=answer["status"],
            amount=Decimal("1000000"),
            channel="mobile_money",
        )

    monkeypatch.setattr(paystack_service, "verify_transaction", verify)
    return answer


# ----------------------------------------------------------------- re-checks


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("success", SubscriptionInvoiceStatus.PAID), ("abandoned", SubscriptionInvoiceStatus.PENDING)],
)
async def test_an_unconfirmed_checkout_is_asked_about_again(
    owner: Actor, db, monkeypatch, paystack, answer, expected
) -> None:
    invoice = await pending_checkout(db, owner)
    paystack["status"] = answer

    await _run(scheduled.recheck_checkouts, db, monkeypatch)

    await db.refresh(invoice)
    assert invoice.status == expected
    assert (await organisation(db, owner)).is_read_only is False


async def test_an_old_checkout_is_left_alone(owner: Actor, db, monkeypatch, paystack) -> None:
    invoice = await pending_checkout(db, owner)
    await db.execute(
        text("UPDATE subscription_invoices SET created_at = now() - interval '4 days' WHERE id = :id"),
        {"id": invoice.id},
    )
    await db.commit()

    await _run(scheduled.recheck_checkouts, db, monkeypatch)

    await db.refresh(invoice)
    assert invoice.status == SubscriptionInvoiceStatus.PENDING


# ----------------------------------------------------------------- notices


@pytest.fixture
def outbox(monkeypatch) -> list[dict]:
    """Messages that would have gone out, with email really configured."""
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test_placeholder")
    sent: list[dict] = []

    async def send(db, **kwargs):
        sent.append(kwargs)
        return [SimpleNamespace(channel=NotificationChannel.EMAIL, status=DeliveryStatus.SENT)]

    monkeypatch.setattr(notification_service, "send", send)
    return sent


def _for(sent: list[dict], organization_id) -> list[str]:
    return [m["body"] for m in sent if m["organization_id"] == organization_id]


async def test_a_card_payer_is_told_the_amount_once(owner: Actor, db, monkeypatch, outbox) -> None:
    subscription = await saved_card_org(db, owner)
    await _property_with_units(owner, 13)
    subscription.next_billing_date = today_nairobi() + timedelta(3)
    await db.commit()

    await _run(scheduled.send_payment_notices, db, monkeypatch)
    await _run(scheduled.send_payment_notices, db, monkeypatch)

    [body] = _for(outbox, subscription.organization_id)
    assert "1,110" in body
    await db.refresh(subscription)
    assert subscription.renewal_noticed_for == subscription.next_billing_date
    assert subscription.renewal_noticed_amount == Decimal("1110.00")


async def test_the_notice_includes_add_ons(owner: Actor, db, monkeypatch, outbox) -> None:
    subscription = await saved_card_org(db, owner)
    await switch_on(db, subscription.organization_id, "analytics")
    subscription.next_billing_date = today_nairobi() + timedelta(3)
    await db.commit()

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    [body] = _for(outbox, subscription.organization_id)
    assert "1,700" in body
    assert "800.00 for add-ons" in body
    await db.refresh(subscription)
    assert subscription.renewal_noticed_amount == Decimal("1700.00")
    assert subscription.amount == Decimal("900.00")


async def test_add_ons_and_extra_units_are_both_named(owner: Actor, db, monkeypatch, outbox) -> None:
    subscription = await saved_card_org(db, owner)
    await _property_with_units(owner, 13)
    await switch_on(db, subscription.organization_id, "analytics")
    subscription.next_billing_date = today_nairobi() + timedelta(3)
    await db.commit()

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    [body] = _for(outbox, subscription.organization_id)
    assert "1,910" in body  # 900 + 3 extra units x 70 + 800
    assert "210.00 for 3 unit(s)" in body
    assert "800.00 for add-ons" in body


async def test_annual_add_ons_are_noticed_at_ten_months(owner: Actor, db, monkeypatch, outbox) -> None:
    subscription = await saved_card_org(db, owner)
    subscription.interval = BillingInterval.ANNUAL
    subscription.amount = Decimal("9000.00")
    await switch_on(db, subscription.organization_id, "analytics")
    subscription.next_billing_date = today_nairobi() + timedelta(3)
    await db.commit()

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    await db.refresh(subscription)
    assert subscription.renewal_noticed_amount == Decimal("17000.00")


async def test_a_gifted_account_is_sent_no_add_on_notice(owner: Actor, db, monkeypatch, outbox) -> None:
    subscription = await saved_card_org(db, owner)
    await switch_on(db, subscription.organization_id, "analytics")
    subscription.next_billing_date = today_nairobi() + timedelta(3)
    await db.commit()
    await set_access(db, owner, AccessSource.GIFT, None, 14)

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    assert _for(outbox, subscription.organization_id) == []
    await db.refresh(subscription)
    assert subscription.renewal_noticed_for is None


async def test_a_message_that_only_reached_the_console_does_not_count(
    owner: Actor, db, monkeypatch, outbox
) -> None:
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)
    subscription = await saved_card_org(db, owner)
    subscription.next_billing_date = today_nairobi() + timedelta(2)
    await db.commit()

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    await db.refresh(subscription)
    assert subscription.renewal_noticed_for is None


@pytest.mark.parametrize(("days", "messages"), [(8, 0), (7, 1), (5, 0), (3, 1), (1, 1), (0, 0)])
async def test_someone_paying_by_hand_is_reminded(
    owner: Actor, db, monkeypatch, outbox, days, messages
) -> None:
    organization = await set_access(db, owner, AccessSource.PAYMENT, today_nairobi() + timedelta(days), 7)

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    bodies = _for(outbox, organization.id)
    assert len(bodies) == messages
    if bodies:
        assert "/settings/billing" in bodies[0]


@pytest.mark.parametrize(
    ("source", "grace"),
    [(AccessSource.GIFT, 14), (AccessSource.TRIAL, 0), (AccessSource.PAYMENT, 0)],  # last: cancelled
)
async def test_gifts_trials_and_cancellations_get_no_payment_reminder(
    owner: Actor, db, monkeypatch, outbox, source, grace
) -> None:
    organization = await set_access(db, owner, source, today_nairobi() + timedelta(3), grace)

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    assert _for(outbox, organization.id) == []


async def test_a_cancelled_card_is_not_announced(owner: Actor, db, monkeypatch, outbox) -> None:
    subscription = await saved_card_org(db, owner)
    subscription.status = SubscriptionStatus.CANCELLED
    subscription.next_billing_date = today_nairobi() + timedelta(2)
    await db.commit()
    await set_access(db, owner, AccessSource.PAYMENT, today_nairobi() + timedelta(1), 0)

    await _run(scheduled.send_payment_notices, db, monkeypatch)

    assert _for(outbox, subscription.organization_id) == []


def test_both_jobs_are_on_the_schedule() -> None:
    scheduled_tasks = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert {"rentflow.recheck_checkouts", "rentflow.send_payment_notices"} <= scheduled_tasks
