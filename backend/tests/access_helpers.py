"""Putting an account into a particular access state for a test."""

import uuid
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import AccessSource
from app.models.organization import Organization
from tests.conftest import Actor


async def organisation(db: AsyncSession, actor: Actor) -> Organization:
    row = await db.get(Organization, uuid.UUID(actor.user["organization_id"]))
    await db.refresh(row)
    return row


async def set_access(
    db: AsyncSession, actor: Actor, source: AccessSource, until: date | None, grace: int = 0
) -> Organization:
    row = await organisation(db, actor)
    row.access_source = source
    row.access_until = until
    row.access_grace_days = grace
    await db.commit()
    await db.refresh(row)
    return row
