"""Scheduled data retention: what the monthly sweep removes, and what it must keep.

The test database is shared across the run and the sweep covers every
organisation, so these assert on the rows each test created, not on totals.
"""

import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.application import ApplicationStatus, TenantApplication
from app.models.demo import DemoDataset
from app.models.security import SecurityEvent, SecurityEventType
from app.models.tenant import Tenancy, TenancyStatus, Tenant
from app.services import demo_service, legal_hold_service, retention_service
from tests.conftest import Actor
from tests.test_portfolio import make_property, make_unit
from tests.test_tenancy import make_tenancy, make_tenant

LONG_AGO = 365 * retention_service.TENANT_RETENTION_YEARS + 30


async def tenant_with_tenancy(
    owner: Actor, db: AsyncSession, *, status: TenancyStatus, ended_days_ago: int
) -> tuple[Tenant, Tenancy]:
    prop = await make_property(owner)
    unit = await make_unit(owner, prop["id"])
    tenant = await make_tenant(owner)
    tenancy = await make_tenancy(owner, tenant["id"], unit["id"])

    row = await db.get(Tenancy, uuid.UUID(tenancy["id"]))
    row.status = status
    row.start_date = date.today() - timedelta(days=ended_days_ago + 365)
    row.end_date = date.today() - timedelta(days=ended_days_ago)
    await db.commit()
    return await db.get(Tenant, uuid.UUID(tenant["id"])), row


async def hold(db: AsyncSession, organization_id: uuid.UUID, entity_type: str, entity_id: uuid.UUID | None):
    await legal_hold_service.place_hold(
        db,
        organization_id=organization_id,
        entity_type=entity_type,
        entity_id=entity_id,
        reason="Dispute in progress",
        placed_by_id=None,
        placed_by_name="Test",
    )
    await db.commit()


async def test_only_long_departed_tenants_are_redacted(owner: Actor, db: AsyncSession) -> None:
    gone, old_tenancy = await tenant_with_tenancy(
        owner, db, status=TenancyStatus.VACATED, ended_days_ago=LONG_AGO
    )
    recent, _ = await tenant_with_tenancy(owner, db, status=TenancyStatus.VACATED, ended_days_ago=30)
    living_here, _ = await tenant_with_tenancy(
        owner, db, status=TenancyStatus.ACTIVE, ended_days_ago=LONG_AGO
    )

    result = await retention_service.sweep(db)

    for row in (gone, recent, living_here, old_tenancy):
        await db.refresh(row)
    assert result["tenants_redacted"] >= 1
    assert gone.full_name == "Erased tenant"
    assert gone.email is None
    assert gone.employer_name is None
    assert gone.emergency_contact_phone is None
    assert recent.full_name == "Peter Otieno"
    assert living_here.full_name == "Peter Otieno"
    # The rental history stays: only the person's details go.
    assert old_tenancy.monthly_rent > 0


async def test_a_legal_hold_keeps_a_tenant_intact(owner: Actor, db: AsyncSession) -> None:
    held, _ = await tenant_with_tenancy(owner, db, status=TenancyStatus.VACATED, ended_days_ago=LONG_AGO)
    await hold(db, held.organization_id, "tenant", held.id)

    await retention_service.sweep(db)

    await db.refresh(held)
    assert held.full_name == "Peter Otieno"


async def test_an_organisation_wide_hold_covers_every_tenant(other_owner: Actor, db: AsyncSession) -> None:
    held, _ = await tenant_with_tenancy(
        other_owner, db, status=TenancyStatus.VACATED, ended_days_ago=LONG_AGO
    )
    await hold(db, held.organization_id, "organization", None)

    await retention_service.sweep(db)

    await db.refresh(held)
    assert held.full_name == "Peter Otieno"


async def application(
    owner: Actor, db: AsyncSession, *, status: ApplicationStatus, decided_days_ago: int
) -> TenantApplication:
    prop = await make_property(owner)
    unit = await make_unit(owner, prop["id"])
    row = TenantApplication(
        organization_id=uuid.UUID(prop["organization_id"]),
        unit_id=uuid.UUID(unit["id"]),
        reference_code=f"APP-{uuid.uuid4().hex[:8]}",
        full_name="Grace Applicant",
        phone_number="254700000002",
        email="grace@example.com",
        employer_name="Example Ltd",
        status=status,
        decided_at=datetime.now(UTC) - timedelta(days=decided_days_ago),
    )
    db.add(row)
    await db.commit()
    return row


async def test_only_old_unsuccessful_applications_are_redacted(owner: Actor, db: AsyncSession) -> None:
    old = retention_service.APPLICATION_RETENTION_DAYS + 5
    rejected = await application(owner, db, status=ApplicationStatus.REJECTED, decided_days_ago=old)
    withdrawn = await application(owner, db, status=ApplicationStatus.WITHDRAWN, decided_days_ago=old)
    approved = await application(owner, db, status=ApplicationStatus.APPROVED, decided_days_ago=old)
    recent = await application(owner, db, status=ApplicationStatus.REJECTED, decided_days_ago=10)
    held = await application(owner, db, status=ApplicationStatus.REJECTED, decided_days_ago=old)
    await hold(db, held.organization_id, "application", held.id)

    result = await retention_service.sweep(db)

    for row in (rejected, withdrawn, approved, recent, held):
        await db.refresh(row)
    assert result["applications_redacted"] >= 2
    for row in (rejected, withdrawn):
        assert row.full_name == "Redacted applicant"
        assert row.phone_number.startswith("redacted-")
        assert row.email is None
        assert row.employer_name is None
    for row in (approved, recent, held):
        assert row.full_name == "Grace Applicant"


async def test_old_security_events_are_deleted(owner: Actor, db: AsyncSession) -> None:
    organization_id = uuid.UUID(owner.user["organization_id"])
    old_age = timedelta(days=retention_service.SECURITY_EVENT_RETENTION_DAYS + 1)
    old = SecurityEvent(
        organization_id=organization_id,
        event_type=SecurityEventType.LOGIN_FAILED,
        created_at=datetime.now(UTC) - old_age,
    )
    new = SecurityEvent(organization_id=organization_id, event_type=SecurityEventType.LOGIN_FAILED)
    db.add_all([old, new])
    await db.commit()
    old_id, new_id = old.id, new.id

    await retention_service.sweep(db)
    db.expunge_all()

    assert await db.get(SecurityEvent, old_id) is None
    assert await db.get(SecurityEvent, new_id) is not None


async def demo_dataset(actor: Actor, db: AsyncSession, *, age_days: int) -> DemoDataset:
    row = DemoDataset(
        organization_id=uuid.UUID(actor.user["organization_id"]),
        created_rows=[],
        created_at=datetime.now(UTC) - timedelta(days=age_days),
    )
    db.add(row)
    await db.commit()
    return row


async def test_abandoned_demo_data_is_removed(owner: Actor, other_owner: Actor, db: AsyncSession) -> None:
    abandoned = await demo_dataset(owner, db, age_days=retention_service.DEMO_DATASET_RETENTION_DAYS + 1)
    fresh = await demo_dataset(other_owner, db, age_days=1)

    await retention_service.sweep(db)

    await db.refresh(abandoned)
    await db.refresh(fresh)
    assert abandoned.removed_at is not None
    assert fresh.removed_at is None


async def test_a_demo_teardown_failure_does_not_stop_the_sweep(
    owner: Actor, db: AsyncSession, monkeypatch
) -> None:
    stuck = await demo_dataset(owner, db, age_days=retention_service.DEMO_DATASET_RETENTION_DAYS + 1)

    async def explode(*args, **kwargs):
        raise RuntimeError("teardown failed")

    monkeypatch.setattr(demo_service, "remove_for_organization", explode)

    result = await retention_service.sweep(db)

    await db.refresh(stuck)
    assert result["demo_datasets_removed"] == 0
    assert stuck.removed_at is None
    # Leave nothing stale behind for other tests sharing this database.
    stuck.removed_at = datetime.now(UTC)
    await db.commit()
