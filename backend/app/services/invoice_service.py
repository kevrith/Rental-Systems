"""Monthly invoicing (US-021).

Invoices are generated per tenancy on its billing day. Generation is idempotent —
one invoice per tenancy per period, enforced by a unique constraint — so the
daily Celery task can run as often as it likes without duplicating charges.

Each invoice charges its own period only. Older unpaid invoices stay open in
their own right, so what a tenant owes is simply the sum of what is unpaid. The
invoice and its message *show* the earlier debt beside this period's charges but
never add it to the invoice total — doing so billed the same month twice.
"""

import calendar
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.billing import (
    Invoice,
    InvoiceLineItem,
    InvoiceStatus,
    LineItemKind,
    Payment,
    PaymentStatus,
)
from app.models.developer import WebhookEvent
from app.models.file import FileCategory, StoredFile
from app.models.notification import NotificationChannel, NotificationType
from app.models.operations import MeterReading, MeterType
from app.models.property import Property, Unit
from app.models.tenant import Tenancy, TenancyStatus, Tenant
from app.services import (
    file_service,
    notification_service,
    pdf_service,
    reference_service,
    service_charge_service,
)

ZERO = Decimal("0.00")
BILLABLE_STATUSES = [TenancyStatus.ACTIVE, TenancyStatus.EXPIRING_SOON, TenancyStatus.NOTICE_GIVEN]


def period_bounds(billing_day: int, today: date) -> tuple[date, date]:
    """The month a bill issued on `today` covers, given the tenancy's billing day."""
    last_day = calendar.monthrange(today.year, today.month)[1]
    start = today.replace(day=min(billing_day, last_day))
    if today < start:
        # Billing day hasn't arrived yet this month — this is the previous cycle.
        previous_month = start - timedelta(days=1)
        last_of_previous = calendar.monthrange(previous_month.year, previous_month.month)[1]
        start = previous_month.replace(day=min(billing_day, last_of_previous))

    next_month_anchor = (start.replace(day=28) + timedelta(days=7)).replace(day=1)
    last_of_next = calendar.monthrange(next_month_anchor.year, next_month_anchor.month)[1]
    end = next_month_anchor.replace(day=min(billing_day, last_of_next)) - timedelta(days=1)
    return start, end


async def outstanding_balance(db: AsyncSession, tenancy_id: uuid.UUID) -> Decimal:
    query = select(func.coalesce(func.sum(Invoice.total - Invoice.amount_paid), 0)).where(
        Invoice.tenancy_id == tenancy_id,
        Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
    )
    return Decimal(await db.scalar(query) or 0)


async def unpaid_from_earlier(db: AsyncSession, invoice: Invoice) -> Decimal:
    """What was still owed on other invoices already raised when this one was."""
    query = select(func.coalesce(func.sum(Invoice.total - Invoice.amount_paid), 0)).where(
        Invoice.tenancy_id == invoice.tenancy_id,
        Invoice.id != invoice.id,
        Invoice.issue_date <= invoice.issue_date,
        Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
    )
    return Decimal(await db.scalar(query) or 0)


async def _unbilled_utilities(db: AsyncSession, unit_id: uuid.UUID, up_to: date) -> list[MeterReading]:
    """Readings recorded on or before `up_to` that no invoice has charged yet.

    The cutoff is the issue date rather than the period start: a reading taken
    mid-period belongs on the next bill raised, and `billed_invoice_id` is what
    guarantees it is charged exactly once (US-026).
    """
    rows = await db.scalars(
        select(MeterReading)
        .where(
            MeterReading.unit_id == unit_id,
            MeterReading.billed_invoice_id.is_(None),
            MeterReading.reading_date <= up_to,
        )
        .order_by(MeterReading.reading_date)
    )
    return list(rows)


async def generate_invoice_for_tenancy(
    db: AsyncSession, tenancy: Tenancy, today: date | None = None, *, notify: bool = True
) -> Invoice | None:
    """Create this period's invoice, or return None if one already exists."""
    today = today or date.today()
    period_start, period_end = period_bounds(tenancy.billing_day, today)

    existing = await db.scalar(
        select(Invoice).where(Invoice.tenancy_id == tenancy.id, Invoice.period_start == period_start)
    )
    if existing:
        return None

    reference = await reference_service.generate_invoice_reference(
        db, Invoice, tenancy.organization_id, period_start
    )

    # Everything is read and assembled before the invoice is added to the session.
    # Assigning `line_items` on a pending object populates the collection outright;
    # appending to an already-flushed one would try to lazily load it first, which
    # async SQLAlchemy cannot do.
    total = ZERO
    month_label = period_start.strftime("%B %Y")
    line_items: list[InvoiceLineItem] = []

    rent = Decimal(tenancy.monthly_rent)
    line_items.append(
        InvoiceLineItem(
            kind=LineItemKind.RENT,
            description=f"Monthly rent — {month_label}",
            quantity=Decimal("1"),
            unit_amount=rent,
            amount=rent,
        )
    )
    total += rent

    billed_readings = []
    for reading in await _unbilled_utilities(db, tenancy.unit_id, today):
        billed_readings.append(reading)
        if reading.amount <= 0:
            continue
        label = "Water" if reading.meter_type == MeterType.WATER else "Electricity"
        line_items.append(
            InvoiceLineItem(
                kind=(
                    LineItemKind.WATER if reading.meter_type == MeterType.WATER else LineItemKind.ELECTRICITY
                ),
                description=(
                    f"{label} — {reading.consumption} units "
                    f"({reading.previous_reading} → {reading.current_reading})"
                ),
                quantity=Decimal(reading.consumption),
                unit_amount=Decimal(reading.rate),
                amount=Decimal(reading.amount),
            )
        )
        total += Decimal(reading.amount)

    # Service charge, apportioned across the building as it stands this month
    # (US-070). Properties without a scheme simply contribute nothing.
    unit = await db.get(Unit, tenancy.unit_id)
    if unit is not None:
        charge, scheme = await service_charge_service.charge_for_unit(db, tenancy.organization_id, unit)
        if scheme is not None and charge > ZERO:
            line_items.append(service_charge_service.line_item_for(charge, period_start, scheme))
            total += charge
            await service_charge_service.record_sinking_fund_contribution(db, scheme, charge, period_start)

    # Parking, if this tenancy holds a billable bay (US-079).
    from app.services import facilities_service

    for bay_number, fee in await facilities_service.parking_charges_for_tenancy(db, tenancy.id):
        line_items.append(
            InvoiceLineItem(
                kind=LineItemKind.OTHER,
                description=f"Parking bay {bay_number} — {month_label}",
                quantity=Decimal("1"),
                unit_amount=fee,
                amount=fee,
            )
        )
        total += fee

    invoice = Invoice(
        organization_id=tenancy.organization_id,
        tenancy_id=tenancy.id,
        reference_code=reference,
        period_start=period_start,
        period_end=period_end,
        issue_date=today,
        due_date=period_start,
        status=InvoiceStatus.PENDING,
        total=total,
        line_items=line_items,
    )
    db.add(invoice)
    await db.flush()

    for reading in billed_readings:
        reading.billed_invoice_id = invoice.id

    # Before the PDF and the message, so both show what is really left to pay.
    await apply_credit(db, tenancy.id)

    await render_invoice_pdf(db, invoice)

    if notify:
        await _notify_tenant(db, invoice, tenancy)

    # Imported lazily to break a cyclic import: webhook_service is called from
    # several services like this one, and is itself called from the scheduler
    # that runs some of them.
    from app.services import webhook_service

    await webhook_service.dispatch(
        db,
        invoice.organization_id,
        WebhookEvent.INVOICE_GENERATED,
        {
            "id": str(invoice.id),
            "reference_code": invoice.reference_code,
            "tenancy_id": str(invoice.tenancy_id),
            "period_start": invoice.period_start.isoformat(),
            "due_date": invoice.due_date.isoformat(),
            "total": str(invoice.total),
        },
    )

    return invoice


async def render_invoice_pdf(db: AsyncSession, invoice: Invoice) -> None:
    from app.models.organization import Organization

    tenancy = await db.get(Tenancy, invoice.tenancy_id)
    tenant = await db.get(Tenant, tenancy.tenant_id) if tenancy else None
    unit = await db.get(Unit, tenancy.unit_id) if tenancy else None
    property_record = await db.get(Property, unit.property_id) if unit else None
    organization = await db.get(Organization, invoice.organization_id)
    if not (tenant and unit and property_record and organization):
        return

    line_items = list(invoice.line_items)
    previous_balance = await unpaid_from_earlier(db, invoice)
    pdf_bytes = pdf_service.render_pdf(
        "invoice.html",
        {
            "organization": organization,
            "logo_url": None,
            "invoice": invoice,
            "line_items": line_items,
            "tenant": tenant,
            "unit": unit,
            "property": property_record,
            "balance": invoice.balance,
            "previous_balance": previous_balance,
            "total_to_pay": invoice.balance + previous_balance,
            "generated_at": date.today(),
        },
    )
    record = await file_service.register_generated(
        db,
        invoice.organization_id,
        data=pdf_bytes,
        filename=f"Invoice-{invoice.reference_code}.pdf",
        category=FileCategory.INVOICE,
        entity_type="tenant",
        entity_id=tenant.id,
    )
    invoice.document_id = record.id


async def _notify_tenant(db: AsyncSession, invoice: Invoice, tenancy: Tenancy) -> None:
    tenant = await db.get(Tenant, tenancy.tenant_id)
    if tenant is None:
        return

    attachment = None
    if invoice.document_id:
        record = await db.get(StoredFile, invoice.document_id)
        if record:
            attachment = notification_service.Attachment(
                url=file_service.to_url(record), filename=record.filename
            )

    earlier = await unpaid_from_earlier(db, invoice)
    parts = [f"This month: KES {pdf_service.format_kes(invoice.total)}"]
    if invoice.amount_paid > 0:
        parts.append(f"Already paid in advance: KES {pdf_service.format_kes(invoice.amount_paid)}")
    if earlier > 0:
        parts.append(f"Unpaid from earlier invoices: KES {pdf_service.format_kes(earlier)}")
    parts.append(f"Total to pay: KES {pdf_service.format_kes(invoice.balance + earlier)}")

    await notification_service.send(
        db,
        recipient=notification_service.Recipient.for_tenant(tenant),
        notification_type=NotificationType.INVOICE_ISSUED,
        title=f"Invoice {invoice.reference_code}",
        body=(
            f"Your rent invoice for {invoice.period_start.strftime('%B %Y')} is ready. "
            f"{'. '.join(parts)}, payable by {invoice.due_date.strftime('%d %b %Y')}."
        ),
        channels=[NotificationChannel.WHATSAPP, NotificationChannel.SMS],
        attachment=attachment,
        entity_type="invoice",
        entity_id=invoice.id,
        organization_id=invoice.organization_id,
    )


async def generate_due_invoices(db: AsyncSession, today: date | None = None) -> int:
    """Every tenancy whose billing day is today gets its invoice. Runs daily."""
    today = today or date.today()
    last_day = calendar.monthrange(today.year, today.month)[1]

    # On a short month, tenancies whose billing day falls past its end bill on the
    # last day instead. `today.day == last_day` is a plain Python bool, so the
    # branch is chosen here rather than composed into the SQL.
    due_today = Tenancy.billing_day == today.day
    if today.day == last_day:
        due_today = due_today | (Tenancy.billing_day > last_day)

    rows = await db.scalars(select(Tenancy).where(Tenancy.status.in_(BILLABLE_STATUSES), due_today))

    created = 0
    for tenancy in rows:
        invoice = await generate_invoice_for_tenancy(db, tenancy, today)
        if invoice is not None:
            created += 1
    if created:
        await db.commit()
    return created


def recalculate_status(invoice: Invoice, today: date | None = None) -> InvoiceStatus:
    today = today or date.today()
    paid = Decimal(invoice.amount_paid)
    total = Decimal(invoice.total)

    if invoice.status == InvoiceStatus.CANCELLED:
        return InvoiceStatus.CANCELLED
    if paid >= total and total > 0:
        return InvoiceStatus.PAID
    if paid > 0:
        return InvoiceStatus.PARTIALLY_PAID
    if invoice.due_date < today:
        return InvoiceStatus.OVERDUE
    return InvoiceStatus.PENDING


async def open_invoices_for_tenancy(db: AsyncSession, tenancy_id: uuid.UUID) -> list[Invoice]:
    """Unpaid invoices, oldest first — payments settle the oldest debt first."""
    rows = await db.scalars(
        select(Invoice)
        .where(
            Invoice.tenancy_id == tenancy_id,
            Invoice.status.notin_([InvoiceStatus.PAID, InvoiceStatus.CANCELLED]),
        )
        .order_by(Invoice.due_date)
    )
    return list(rows)


async def apply_payment(db: AsyncSession, payment: Payment, amount: Decimal) -> Decimal:
    """Put `amount` of this payment against open invoices; return what is left over."""
    remaining = Decimal(amount)
    for invoice in await open_invoices_for_tenancy(db, payment.tenancy_id):
        if remaining <= 0:
            break
        owed = Decimal(invoice.total) - Decimal(invoice.amount_paid)
        if owed <= 0:
            continue
        applied = min(owed, remaining)
        invoice.amount_paid = Decimal(invoice.amount_paid) + applied
        invoice.status = recalculate_status(invoice)
        remaining -= applied
        if payment.invoice_id is None:
            payment.invoice_id = invoice.id
    await db.flush()
    return remaining


async def apply_credit(db: AsyncSession, tenancy_id: uuid.UUID) -> None:
    """Spend any money a tenant paid in advance, oldest payment first."""
    payments = await db.scalars(
        select(Payment)
        .where(
            Payment.tenancy_id == tenancy_id,
            Payment.status == PaymentStatus.CONFIRMED,
            Payment.unapplied_amount > 0,
        )
        .order_by(Payment.payment_date, Payment.created_at)
    )
    for payment in payments.all():
        payment.unapplied_amount = await apply_payment(db, payment, payment.unapplied_amount)
    await db.flush()
