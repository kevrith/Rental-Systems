"""A tenant says they paid by M-Pesa and gives the confirmation code.

Anyone can type a code, or a whole message, so a claim is never proof. It is a
pending payment in the same approval queue held cash uses: nothing is allocated,
receipted or counted until someone who can check the landlord's M-Pesa accepts
it. Only the code and amount are kept; the pasted text is neither stored nor
logged.
"""

import re
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgContext
from app.core.permissions import Permission, role_has
from app.models.billing import Payment, PaymentMethod, PaymentStatus
from app.models.notification import NotificationChannel, NotificationType
from app.models.tenant import Tenancy, Tenant
from app.models.user import User, UserRole
from app.services import audit_service, notification_service, reference_service
from app.services.pdf_service import format_kes

MAX_WAITING_CLAIMS = 3

# An M-Pesa code is ten characters mixing letters and digits.
_CODE = re.compile(r"\b(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*[0-9])[A-Z0-9]{10}\b")
_CODE_BEFORE_CONFIRMED = re.compile(rf"({_CODE.pattern})\s+CONFIRMED")


def extract_code(text: str) -> str | None:
    """The confirmation code in what a tenant typed or pasted, if there is one.

    A pasted message can hold other things shaped like a code (an account number,
    say), so the one immediately before "Confirmed" wins.
    """
    upper = text.upper()
    confirmed = _CODE_BEFORE_CONFIRMED.search(upper)
    if confirmed:
        return confirmed.group(1)
    found = _CODE.search(upper)
    return found.group(0) if found else None


async def submit_claim(
    db: AsyncSession,
    context: OrgContext,
    *,
    tenancy: Tenancy,
    amount: Decimal,
    text: str,
    request: Request | None = None,
) -> Payment:
    code = extract_code(text)
    if code is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="We could not find an M-Pesa code. It is 10 characters, at the start of the message.",
        )

    # Held until commit, so two taps on "Send" are checked one after the other
    # rather than both passing the checks below.
    await db.execute(select(Tenancy.id).where(Tenancy.id == tenancy.id).with_for_update())

    # A waiting claim blocks only the tenant who sent it: otherwise one person's
    # typing mistake (or worse) would stop the real payer from sending theirs.
    already = await db.scalar(
        select(Payment.id).where(
            Payment.organization_id == context.organization_id,
            or_(
                (Payment.mpesa_receipt == code),
                (Payment.claimed_code == code)
                & (Payment.tenancy_id == tenancy.id)
                & (Payment.status == PaymentStatus.PENDING)
                & Payment.requires_approval.is_(True),
            ),
        )
    )
    if already is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That M-Pesa code has already been sent or recorded",
        )

    waiting = await db.scalar(
        select(func.count(Payment.id)).where(
            Payment.tenancy_id == tenancy.id,
            Payment.status == PaymentStatus.PENDING,
            Payment.requires_approval.is_(True),
            Payment.claimed_code.is_not(None),
        )
    )
    if (waiting or 0) >= MAX_WAITING_CLAIMS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You already have payments waiting to be checked. Wait for your landlord to review them.",
        )

    tenant = await db.get(Tenant, tenancy.tenant_id)
    reference = await reference_service.generate_reference(db, Payment, context.organization_id, "PMT")
    payment = Payment(
        organization_id=context.organization_id,
        reference_code=reference,
        tenancy_id=tenancy.id,
        amount=amount,
        method=PaymentMethod.MPESA,
        status=PaymentStatus.PENDING,
        requires_approval=True,
        claimed_code=code,
        payment_date=date.today(),
        phone_number=tenant.phone_number if tenant else None,
        recorded_by_id=context.user.id,
    )
    db.add(payment)
    await db.flush()

    await _tell_approvers(db, context, payment, tenancy, tenant)
    audit_service.record(
        db,
        organization_id=context.organization_id,
        action="payment.claimed",
        entity_type="payment",
        entity_id=payment.id,
        actor=context.user,
        summary=f"Tenant sent code {code} for KES {format_kes(amount)} on {tenancy.reference_code}",
        request=request,
    )
    await db.commit()
    await db.refresh(payment)
    return payment


async def _tell_approvers(
    db: AsyncSession, context: OrgContext, payment: Payment, tenancy: Tenancy, tenant: Tenant | None
) -> None:
    approvers = await db.scalars(
        select(User).where(
            User.organization_id == context.organization_id,
            User.id != context.user.id,
            User.role.in_([role for role in UserRole if role_has(role, Permission.PAYMENT_APPROVE)]),
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        )
    )
    who = tenant.full_name if tenant else tenancy.reference_code
    for approver in approvers:
        await notification_service.send(
            db,
            recipient=notification_service.Recipient.for_user(approver),
            notification_type=NotificationType.PAYMENT_APPROVAL,
            title="A tenant says they have paid",
            body=(
                f"{who} sent M-Pesa code {payment.claimed_code} for KES {format_kes(payment.amount)}. "
                "Check your M-Pesa messages, then accept or reject it."
            ),
            channels=[NotificationChannel.IN_APP, NotificationChannel.PUSH, NotificationChannel.WHATSAPP],
            entity_type="payment",
            entity_id=payment.id,
        )
