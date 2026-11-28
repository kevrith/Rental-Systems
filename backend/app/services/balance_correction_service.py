"""One-off correction of balances raised before invoices charged one period each.

Invoice generation used to add every earlier unpaid amount to the new invoice
while leaving the earlier invoices open, so the same debt was counted twice. It
also left overpayments unapplied. This removes the carried-forward lines and puts
the money already received against what is really owed.

Safe to run again: a tenancy that is already right is left alone.
"""

import uuid
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import (
    Invoice,
    InvoiceStatus,
    LineItemKind,
    Payment,
    PaymentStatus,
    Receipt,
)
from app.models.property import Unit
from app.models.tenant import Tenancy, Tenant
from app.services import audit_service, invoice_service
from app.services.pdf_service import format_kes

ZERO = Decimal("0.00")

# The exact wording the old generator wrote. Opening balances brought in by the
# tenant import use the same line kind but are real debt, and must not match.
CARRIED_FORWARD = "Balance brought forward from previous invoices"


@dataclass
class InvoiceChange:
    id: uuid.UUID
    reference: str
    total_before: Decimal
    total_after: Decimal
    paid_before: Decimal
    paid_after: Decimal


@dataclass
class TenancyCorrection:
    tenancy_reference: str
    tenant_name: str
    unit_number: str
    owed_before: Decimal
    owed_after: Decimal
    credit_before: Decimal
    credit_after: Decimal
    invoices: list[InvoiceChange] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


async def run(db: AsyncSession, *, apply: bool) -> list[TenancyCorrection]:
    """Correct every affected tenancy. With `apply=False`, report and roll back."""
    tenancy_ids = list(await db.scalars(select(Invoice.tenancy_id).distinct()))
    corrections = []
    for tenancy_id in tenancy_ids:
        tenancy = await db.get(Tenancy, tenancy_id)
        if tenancy is None:
            continue
        result = await _correct_tenancy(db, tenancy)
        if result is None:
            continue
        corrections.append(result)
        if apply:
            await _record(db, tenancy, result)

    if apply:
        await db.commit()
    else:
        await db.rollback()
    return corrections


async def _credit(db: AsyncSession, tenancy_id: uuid.UUID) -> Decimal:
    total = await db.scalar(
        select(func.coalesce(func.sum(Payment.unapplied_amount), 0)).where(
            Payment.tenancy_id == tenancy_id, Payment.status == PaymentStatus.CONFIRMED
        )
    )
    return Decimal(total or 0)


async def _correct_tenancy(db: AsyncSession, tenancy: Tenancy) -> TenancyCorrection | None:
    owed_before = await invoice_service.outstanding_balance(db, tenancy.id)
    credit_before = await _credit(db, tenancy.id)
    invoices = list(
        await db.scalars(
            select(Invoice)
            .where(Invoice.tenancy_id == tenancy.id, Invoice.status != InvoiceStatus.CANCELLED)
            .order_by(Invoice.due_date)
        )
    )
    before = {row.id: (Decimal(row.total), Decimal(row.amount_paid)) for row in invoices}
    notes: list[str] = []

    # 1. Take the carried-forward amounts off, freeing any money paid against them.
    freed = ZERO
    for invoice in invoices:
        await db.refresh(invoice, ["line_items"])
        carried = [
            item
            for item in invoice.line_items
            if item.kind == LineItemKind.ARREARS and item.description == CARRIED_FORWARD
        ]
        if not carried:
            continue
        if any(item.kind == LineItemKind.LATE_FEE for item in invoice.line_items):
            notes.append(
                f"{invoice.reference_code} has a late fee that may have been worked out "
                "on the inflated amount; waive it if so"
            )
        amount = sum((Decimal(item.amount) for item in carried), ZERO)
        for item in carried:
            invoice.line_items.remove(item)
        invoice.total = Decimal(invoice.total) - amount
        if Decimal(invoice.amount_paid) > invoice.total:
            freed += Decimal(invoice.amount_paid) - invoice.total
            invoice.amount_paid = invoice.total
        invoice.status = invoice_service.recalculate_status(invoice)
    await db.flush()

    # 2. Money that is now spare goes against what is still open, oldest first.
    for invoice in await invoice_service.open_invoices_for_tenancy(db, tenancy.id):
        if freed <= ZERO:
            break
        applied = min(Decimal(invoice.total) - Decimal(invoice.amount_paid), freed)
        if applied <= ZERO:
            continue
        invoice.amount_paid = Decimal(invoice.amount_paid) + applied
        invoice.status = invoice_service.recalculate_status(invoice)
        freed -= applied
    await db.flush()

    # 3. Whatever receipted money exceeds what invoices have absorbed is an
    #    advance. Imported history has no receipt and so never becomes one.
    payments = list(
        await db.scalars(
            select(Payment)
            .join(Receipt, Receipt.payment_id == Payment.id)
            .where(Payment.tenancy_id == tenancy.id, Payment.status == PaymentStatus.CONFIRMED)
            .order_by(Payment.payment_date.desc(), Payment.created_at.desc())
        )
    )
    received = sum((Decimal(row.amount) for row in payments), ZERO)
    absorbed = sum((Decimal(row.amount_paid) for row in invoices), ZERO)
    spare = max(ZERO, received - absorbed)
    if freed > spare:
        notes.append(
            f"KES {format_kes(freed - spare)} of imported payments no longer matches any invoice; check it"
        )
    for payment in payments:
        payment.unapplied_amount = min(Decimal(payment.amount), spare)
        spare -= payment.unapplied_amount
    await db.flush()
    await invoice_service.apply_credit(db, tenancy.id)

    changes = [
        InvoiceChange(
            id=row.id,
            reference=row.reference_code,
            total_before=before[row.id][0],
            total_after=Decimal(row.total),
            paid_before=before[row.id][1],
            paid_after=Decimal(row.amount_paid),
        )
        for row in invoices
        if before[row.id] != (Decimal(row.total), Decimal(row.amount_paid))
    ]
    credit_after = await _credit(db, tenancy.id)
    if not changes and credit_after == credit_before:
        return None
    if credit_after > ZERO:
        notes.append(
            f"KES {format_kes(credit_after)} is held as paid in advance and will settle "
            "the next invoice; check it is not a deposit"
        )

    tenant = await db.get(Tenant, tenancy.tenant_id)
    unit = await db.get(Unit, tenancy.unit_id)
    return TenancyCorrection(
        tenancy_reference=tenancy.reference_code,
        tenant_name=tenant.full_name if tenant else "?",
        unit_number=unit.unit_number if unit else "?",
        owed_before=owed_before,
        owed_after=await invoice_service.outstanding_balance(db, tenancy.id),
        credit_before=credit_before,
        credit_after=credit_after,
        invoices=changes,
        notes=notes,
    )


async def _record(db: AsyncSession, tenancy: Tenancy, result: TenancyCorrection) -> None:
    """Re-issue the changed invoice PDFs and leave an audit trail."""
    for change in result.invoices:
        invoice = await db.get(Invoice, change.id)
        if invoice is not None:
            await db.refresh(invoice, ["line_items"])
            await invoice_service.render_invoice_pdf(db, invoice)

    audit_service.record(
        db,
        organization_id=tenancy.organization_id,
        action="invoice.balance_corrected",
        entity_type="tenancy",
        entity_id=tenancy.id,
        summary=(
            f"Balance on {tenancy.reference_code} corrected from KES {format_kes(result.owed_before)} "
            f"to KES {format_kes(result.owed_after)}"
        ),
        changes={
            change.reference: {
                "total": [str(change.total_before), str(change.total_after)],
                "amount_paid": [str(change.paid_before), str(change.paid_after)],
            }
            for change in result.invoices
        },
    )
