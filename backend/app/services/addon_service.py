"""Add-ons staff switch on for a customer (see `app.core.plans.ADDONS`).

An add-on is recorded and billed; only extra storage changes what the account
can do. It is billed from the next renewal notice, never part-way through a
period, and at the price it was switched on at.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fastapi import HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import today_nairobi
from app.core.plans import ADDONS, STORAGE_ADDON_GB, Addon, addon_cost
from app.models.organization import Organization, SubscriptionPlan
from app.models.organization_addon import OrganizationAddon
from app.models.user import User
from app.services import audit_service


@dataclass(frozen=True, slots=True)
class AddonState:
    key: str
    name: str
    monthly: Decimal
    included: bool
    active: bool
    started_on: date | None
    added_by_name: str | None


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _catalogue_entry(key: str) -> Addon:
    addon = ADDONS.get(key)
    if addon is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown add-on")
    return addon


async def _active_rows(db: AsyncSession, organization_id: uuid.UUID) -> dict[str, OrganizationAddon]:
    rows = await db.scalars(
        select(OrganizationAddon)
        .where(OrganizationAddon.organization_id == organization_id, OrganizationAddon.ended_on.is_(None))
        .execution_options(populate_existing=True)
    )
    return {row.addon: row for row in rows}


async def list_states(db: AsyncSession, organization: Organization) -> list[AddonState]:
    active = await _active_rows(db, organization.id)
    adders: dict[uuid.UUID, str] = {}
    ids = {row.added_by_id for row in active.values() if row.added_by_id}
    if ids:
        adders = {user.id: user.full_name for user in await db.scalars(select(User).where(User.id.in_(ids)))}
    states = []
    for addon in ADDONS.values():
        row = active.get(addon.key)
        states.append(
            AddonState(
                key=addon.key,
                name=addon.name,
                monthly=row.monthly_price if row else addon.monthly,
                included=organization.subscription_plan in addon.included_on,
                active=row is not None,
                started_on=row.started_on if row else None,
                added_by_name=adders.get(row.added_by_id) if row and row.added_by_id else None,
            )
        )
    return states


async def start(
    db: AsyncSession,
    organization: Organization,
    staff: User,
    key: str,
    *,
    request: Request | None = None,
) -> None:
    addon = _catalogue_entry(key)
    if organization.subscription_plan in addon.included_on:
        raise _conflict("Already included in this customer's plan")
    if key in await _active_rows(db, organization.id):
        raise _conflict("Already switched on")

    db.add(
        OrganizationAddon(
            organization_id=organization.id,
            addon=key,
            monthly_price=addon.monthly,
            started_on=today_nairobi(),
            added_by_id=staff.id,
        )
    )
    audit_service.record(
        db,
        organization_id=organization.id,
        action="organization.addon_started",
        entity_type="organization",
        entity_id=organization.id,
        actor=staff,
        summary=f"RentFlow staff switched on {addon.name} (KES {addon.monthly:,.0f} a month)",
        request=request,
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        # Two requests at once: the unique index let only one through.
        await db.rollback()
        raise _conflict("Already switched on") from exc


async def end(
    db: AsyncSession,
    organization: Organization,
    staff: User,
    key: str,
    *,
    request: Request | None = None,
) -> None:
    addon = _catalogue_entry(key)
    row = (await _active_rows(db, organization.id)).get(key)
    if row is None:
        raise _conflict("Not switched on")

    row.ended_on = today_nairobi()
    audit_service.record(
        db,
        organization_id=organization.id,
        action="organization.addon_ended",
        entity_type="organization",
        entity_id=organization.id,
        actor=staff,
        summary=f"RentFlow staff switched off {addon.name}",
        request=request,
    )
    await db.commit()


async def renewal_cost(
    db: AsyncSession, organization_id: uuid.UUID, plan: SubscriptionPlan, *, annual: bool
) -> Decimal:
    """One renewal's worth of add-ons, leaving out any the plan already includes."""
    total = Decimal("0")
    for key, row in (await _active_rows(db, organization_id)).items():
        addon = ADDONS.get(key)
        if addon is not None and plan not in addon.included_on:
            total += addon_cost(row.monthly_price, annual=annual)
    return total


async def extra_storage_gb(db: AsyncSession, organization_id: uuid.UUID) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(OrganizationAddon)
        .where(
            OrganizationAddon.organization_id == organization_id,
            OrganizationAddon.addon == "extra_storage",
            OrganizationAddon.ended_on.is_(None),
        )
    )
    return int(count or 0) * STORAGE_ADDON_GB
