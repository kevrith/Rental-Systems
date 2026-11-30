"""Scheduled task monitoring API — Phase 2 (US-056).

The platform's background jobs are what makes the product run on autopilot;
these endpoints are how anyone finds out when one of them has stopped.

Beat tasks sweep every organisation, so what they report is platform state
rather than tenant data. Read access is granted to anyone who can manage an
organisation — an owner is entitled to know whether invoice generation ran.
Re-running a task by hand affects every tenant at once, so it lives with the
rest of the admin area, in `endpoints.internal`.
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import OrgContext, require
from app.core.database import get_db
from app.core.permissions import Permission
from app.services import task_monitor_service

router = APIRouter()


@router.get("")
async def task_overview(
    limit: int = Query(default=20, ge=1, le=100),
    context: OrgContext = Depends(require(Permission.ORG_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """Every scheduled task with its last run, recent failures and health."""
    return await task_monitor_service.overview(db, limit=limit)


@router.get("/{task_name}/history")
async def task_history(
    task_name: str,
    limit: int = Query(default=50, ge=1, le=200),
    context: OrgContext = Depends(require(Permission.ORG_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    return await task_monitor_service.history(db, task_name, limit)
