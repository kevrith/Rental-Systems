"""Correcting invoices raised while unpaid months were billed twice."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import Invoice, InvoiceLineItem, InvoiceStatus, LineItemKind, Payment
from app.models.tenant import Tenancy
from app.services import balance_correction_service as correction
from app.services import import_service, invoice_service
from tests.conftest import Actor
from tests.test_invoice_balances import (
    LAST_MONTH,
    NEXT_MONTH,
    THIS_MONTH,
    balances,
    bill,
    everywhere,
    pay,
    start,
)


async def carry_forward_the_old_way(db, invoice: Invoice, amount: str) -> None:
    """Recreate what invoice generation used to write."""
    invoice.line_items.append(
        InvoiceLineItem(
            kind=LineItemKind.ARREARS,
            description="Balance brought forward from previous invoices",
            quantity=Decimal("1"),
            unit_amount=Decimal(amount),
            amount=Decimal(amount),
        )
    )
    invoice.total = Decimal(invoice.total) + Decimal(amount)
    await db.commit()


async def two_months_the_old_way(owner: Actor, db) -> tuple[Tenancy, Invoice, Invoice]:
    tenancy = await start(owner, db)
    older = await bill(db, tenancy, LAST_MONTH)
    newer = await bill(db, tenancy, THIS_MONTH)
    await carry_forward_the_old_way(db, newer, "4000.00")
    return tenancy, older, newer


async def correct(db, tenancy: Tenancy, *, apply: bool = True) -> list[correction.TenancyCorrection]:
    """Run in a fresh session, as the script does, and report this tenancy only.

    The run covers every organisation, and the test database is shared.
    """
    async with AsyncSession(db.bind, expire_on_commit=False, autoflush=False) as session:
        result = await correction.run(session, apply=apply)
    return [row for row in result if row.tenancy_reference == tenancy.reference_code]


async def test_the_double_billed_month_is_removed(owner: Actor, db) -> None:
    tenancy, _, newer = await two_months_the_old_way(owner, db)
    assert await balances(owner, tenancy) == everywhere("12000.00")

    [report] = await correct(db, tenancy)

    assert (report.owed_before, report.owed_after) == (Decimal("12000.00"), Decimal("8000.00"))
    assert await balances(owner, tenancy) == everywhere("8000.00")
    await db.refresh(newer, ["total", "line_items"])
    assert newer.total == Decimal("4000.00")
    assert [item.kind for item in newer.line_items] == [LineItemKind.RENT]


async def test_a_tenant_who_paid_the_real_debt_is_cleared(owner: Actor, db) -> None:
    tenancy, older, newer = await two_months_the_old_way(owner, db)
    await pay(owner, tenancy, "8000.00")

    await correct(db, tenancy)

    assert await balances(owner, tenancy) == everywhere("0.00")
    for invoice in (older, newer):
        await db.refresh(invoice)
        assert invoice.status == InvoiceStatus.PAID


async def test_money_paid_for_the_double_billed_month_becomes_an_advance(owner: Actor, db) -> None:
    tenancy, _, _ = await two_months_the_old_way(owner, db)
    await pay(owner, tenancy, "12000.00")

    [report] = await correct(db, tenancy)

    assert report.credit_after == Decimal("4000.00")
    following = await bill(db, tenancy, NEXT_MONTH)
    assert following.status == InvoiceStatus.PAID


async def test_an_overpayment_recorded_before_the_fix_is_applied(owner: Actor, db) -> None:
    tenancy = await start(owner, db)
    await bill(db, tenancy, LAST_MONTH)
    await pay(owner, tenancy, "6000.00")
    payment = await db.scalar(select(Payment).where(Payment.tenancy_id == tenancy.id))
    payment.unapplied_amount = Decimal("0.00")  # the old code recorded nothing
    await db.commit()
    # Raised without the advance being applied, as it would have been.
    await bill(db, tenancy, THIS_MONTH)

    [report] = await correct(db, tenancy)

    assert (report.owed_before, report.owed_after) == (Decimal("4000.00"), Decimal("2000.00"))


async def test_a_preview_changes_nothing(owner: Actor, db) -> None:
    tenancy, _, _ = await two_months_the_old_way(owner, db)

    [report] = await correct(db, tenancy, apply=False)

    assert report.owed_after == Decimal("8000.00")
    still = await invoice_service.outstanding_balance(db, tenancy.id)
    assert still == Decimal("12000.00")


async def test_running_it_twice_changes_nothing_the_second_time(owner: Actor, db) -> None:
    tenancy, _, _ = await two_months_the_old_way(owner, db)
    await pay(owner, tenancy, "12000.00")
    await correct(db, tenancy)

    assert await correct(db, tenancy) == []


async def test_an_opening_balance_from_import_is_real_debt_and_stays(owner: Actor, db) -> None:
    from types import SimpleNamespace

    tenancy = await start(owner, db)
    context = SimpleNamespace(organization_id=tenancy.organization_id)
    await import_service._record_opening_balance(db, context, tenancy, Decimal("7000.00"))
    await db.commit()

    assert await correct(db, tenancy) == []
    assert await balances(owner, tenancy) == everywhere("7000.00")


async def test_imported_history_is_not_turned_into_an_advance(owner: Actor, db) -> None:
    from types import SimpleNamespace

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
    await bill(db, tenancy, THIS_MONTH)

    assert await correct(db, tenancy) == []
    assert await balances(owner, tenancy) == everywhere("4000.00")
