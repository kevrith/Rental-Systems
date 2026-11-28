"""What a tenant owes: no month billed twice, and no overpayment lost."""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models.billing import Invoice, InvoiceStatus
from app.models.notification import Notification, NotificationType
from app.models.property import LateFeeType, Property, Unit
from app.models.tenant import Tenancy
from app.services import import_service, invoice_service, late_fee_service
from app.tasks import scheduled
from tests.conftest import Actor
from tests.test_billing import setup_tenancy

THIS_MONTH = date.today().replace(day=1)
LAST_MONTH = (THIS_MONTH - timedelta(days=1)).replace(day=1)
MONTH_BEFORE_LAST = (LAST_MONTH - timedelta(days=1)).replace(day=1)
NEXT_MONTH = (THIS_MONTH + timedelta(days=32)).replace(day=1)


async def start(owner: Actor, db, rent: str = "4000.00") -> Tenancy:
    setup = await setup_tenancy(owner, rent=rent)
    tenancy = await db.get(Tenancy, uuid.UUID(setup["tenancy"]["id"]))
    assert tenancy is not None
    return tenancy


async def bill(db, tenancy: Tenancy, when: date, *, notify: bool = False) -> Invoice:
    invoice = await invoice_service.generate_invoice_for_tenancy(db, tenancy, when, notify=notify)
    await db.commit()
    assert invoice is not None
    return invoice


async def pay(owner: Actor, tenancy: Tenancy, amount: str) -> None:
    response = await owner.post(
        "/api/v1/payments",
        json={
            "tenancy_id": str(tenancy.id),
            "amount": amount,
            "payment_date": date.today().isoformat(),
            "method": "cash",
            "notes": "Collected",
        },
    )
    assert response.status_code == 201, response.text


async def balances(owner: Actor, tenancy: Tenancy) -> dict[str, Decimal]:
    """The same debt as each screen reports it."""
    detail = (await owner.get(f"/api/v1/tenancies/{tenancy.id}")).json()
    listing = (await owner.get("/api/v1/tenants")).json()
    rows = listing["items"] if isinstance(listing, dict) else listing
    arrears = (await owner.get("/api/v1/arrears")).json()
    return {
        "tenancy_page": Decimal(detail["balance"]),
        "tenant_list": Decimal(rows[0]["balance"]),
        "arrears": Decimal(arrears["total_arrears"]),
    }


def everywhere(amount: str) -> dict[str, Decimal]:
    value = Decimal(amount)
    return {"tenancy_page": value, "tenant_list": value, "arrears": value}


async def test_every_screen_agrees_on_what_is_owed_after_two_unpaid_months(owner: Actor, db) -> None:
    tenancy = await start(owner, db)
    await bill(db, tenancy, LAST_MONTH)
    current = await bill(db, tenancy, THIS_MONTH)

    assert Decimal(current.total) == Decimal("4000.00")
    assert await balances(owner, tenancy) == everywhere("8000.00")


async def test_paying_what_is_owed_clears_the_tenant(owner: Actor, db) -> None:
    tenancy = await start(owner, db)
    await bill(db, tenancy, LAST_MONTH)
    await bill(db, tenancy, THIS_MONTH)

    await pay(owner, tenancy, "8000.00")

    assert await balances(owner, tenancy) == everywhere("0.00")


async def test_the_tenant_is_told_the_whole_amount_to_pay(owner: Actor, db) -> None:
    tenancy = await start(owner, db)
    await bill(db, tenancy, LAST_MONTH)
    current = await bill(db, tenancy, THIS_MONTH, notify=True)

    body = await db.scalar(
        select(Notification.body)
        .where(
            Notification.notification_type == NotificationType.INVOICE_ISSUED,
            Notification.entity_id == current.id,
        )
        .limit(1)
    )

    assert "This month: KES 4,000.00" in body
    assert "Unpaid from earlier invoices: KES 4,000.00" in body
    assert "Total to pay: KES 8,000.00" in body


async def test_an_overpayment_settles_the_next_invoice(owner: Actor, db) -> None:
    tenancy = await start(owner, db)
    await bill(db, tenancy, THIS_MONTH)
    await pay(owner, tenancy, "6000.00")

    following = await bill(db, tenancy, NEXT_MONTH)

    assert Decimal(following.amount_paid) == Decimal("2000.00")
    assert following.status == InvoiceStatus.PARTIALLY_PAID
    assert await balances(owner, tenancy) == everywhere("2000.00")


async def test_a_large_advance_is_used_up_one_invoice_at_a_time(owner: Actor, db) -> None:
    tenancy = await start(owner, db)
    await pay(owner, tenancy, "6000.00")

    first = await bill(db, tenancy, THIS_MONTH)
    second = await bill(db, tenancy, NEXT_MONTH)

    assert first.status == InvoiceStatus.PAID
    assert Decimal(second.amount_paid) == Decimal("2000.00")


async def test_imported_payment_history_is_not_treated_as_an_advance(owner: Actor, db) -> None:
    """Old payments typed in from a spreadsheet paid for months billed elsewhere."""
    tenancy = await start(owner, db)
    row = {
        "tenancy_id": str(tenancy.id),
        "amount": "48000.00",
        "payment_date": LAST_MONTH.isoformat(),
        "method": "cash",
        "reference": None,
        "notes": "history",
    }
    context = SimpleNamespace(organization_id=tenancy.organization_id, user=SimpleNamespace(id=None))
    await import_service._commit_one_payment(db, context, row)
    await db.commit()

    invoice = await bill(db, tenancy, THIS_MONTH)

    assert Decimal(invoice.amount_paid) == Decimal("0.00")


async def test_a_late_fee_message_states_everything_the_tenant_owes(owner: Actor, db) -> None:
    tenancy = await start(owner, db)
    unit = await db.get(Unit, tenancy.unit_id)
    property_record = await db.get(Property, unit.property_id)
    property_record.late_fee_type = LateFeeType.FIXED
    property_record.late_fee_amount = Decimal("100.00")
    await db.commit()
    await bill(db, tenancy, MONTH_BEFORE_LAST)
    await bill(db, tenancy, LAST_MONTH)

    await late_fee_service.apply_late_fees(db)

    bodies = list(
        await db.scalars(
            select(Notification.body).where(
                Notification.notification_type == NotificationType.LATE_FEE_APPLIED
            )
        )
    )
    assert any("Total outstanding: KES 8,200.00" in body for body in bodies)


async def test_a_rent_reminder_still_mentions_earlier_unpaid_months(
    owner: Actor, db, monkeypatch: pytest.MonkeyPatch
) -> None:
    tenancy = await start(owner, db)
    await bill(db, tenancy, LAST_MONTH)
    current = await bill(db, tenancy, THIS_MONTH)
    current.due_date = date.today()
    await db.commit()

    # Run the task's own body against this test's session.
    captured = []
    monkeypatch.setattr(scheduled, "run_async", lambda work: captured.append(work) or 0)
    scheduled.send_rent_reminders.run.__wrapped__()
    await captured[0](db)
    await db.commit()

    body = await db.scalar(
        select(Notification.body)
        .where(
            Notification.notification_type == NotificationType.RENT_REMINDER,
            Notification.entity_id == current.id,
        )
        .limit(1)
    )
    assert "your rent of KES 4,000.00" in body
    assert "Total to pay including other unpaid invoices: KES 8,000.00" in body
