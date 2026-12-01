"""How many units an account is billed for.

Archived units are history, and sample data is ours, not theirs: neither counts.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.demo import DemoDataset
from app.models.property import Unit


async def billable_units(db: AsyncSession, organization_id: uuid.UUID) -> int:
    ledgers = await db.scalars(
        select(DemoDataset.created_rows).where(
            DemoDataset.organization_id == organization_id, DemoDataset.removed_at.is_(None)
        )
    )
    sample = {uuid.UUID(row["id"]) for rows in ledgers for row in rows if row.get("table") == "units"}

    query = select(func.count(Unit.id)).where(
        Unit.organization_id == organization_id, Unit.is_archived.is_(False)
    )
    if sample:
        query = query.where(Unit.id.not_in(sample))
    return await db.scalar(query) or 0
