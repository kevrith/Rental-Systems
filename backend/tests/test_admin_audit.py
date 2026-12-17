"""Every change made from the admin area lands in the audit log.

The first test is the guard: a new admin route that changes something has to be
added to `ADMIN_AUDIT_ACTIONS` before the suite passes again.
"""

import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import internal
from app.models.audit import AuditLog
from app.models.customer_success import CustomerSuccessAlert
from app.models.user import User
from app.tasks.celery_app import celery_app
from tests.conftest import Actor, make_platform_staff, unique_phone, unique_suffix
from tests.test_portfolio import make_property, make_unit

ADMIN_AUDIT_ACTIONS: dict[tuple[str, str], str] = {
    ("PATCH", "/users/{user_id}/toggle-active"): "user.disabled",
    ("POST", "/users/{user_id}/reset-password"): "user.password_reset_link_issued",
    ("POST", "/users/{user_id}/phone-code"): "user.phone_code_issued",
    ("POST", "/users/{user_id}/revoke-sessions"): "user.sessions_revoked",
    ("POST", "/users/{user_id}/impersonate"): "user.impersonated",
    ("POST", "/alerts/{alert_id}/acknowledge"): "alert.acknowledged",
    ("PATCH", "/organizations/{organization_id}/plan"): "organization.plan_changed",
    ("POST", "/organizations/{organization_id}/gift"): "organization.gift_given",
    ("POST", "/organizations/{organization_id}/gift/end"): "organization.gift_ended",
    ("POST", "/organizations/{organization_id}/addons/{key}/start"): "organization.addon_started",
    ("POST", "/organizations/{organization_id}/addons/{key}/end"): "organization.addon_ended",
    ("POST", "/organizations/{organization_id}/subscription-payments"): "subscription.payment_recorded",
    (
        "POST",
        "/organizations/{organization_id}/subscription-payments/{invoice_id}/void",
    ): "subscription.payment_voided",
    ("POST", "/organizations"): "organization.created",
    ("POST", "/organizations/{organization_id}/suspend"): "organization.suspended",
    ("POST", "/organizations/{organization_id}/reactivate"): "organization.reactivated",
    ("POST", "/organizations/{organization_id}/units"): "unit.created",
    ("PATCH", "/organizations/{organization_id}/units/{unit_id}"): "unit.updated",
    ("DELETE", "/organizations/{organization_id}/units/{unit_id}"): "unit.archived",
    ("POST", "/organizations/{organization_id}/tenants"): "tenant.created",
    ("PATCH", "/organizations/{organization_id}/tenants/{tenant_id}"): "tenant.updated",
    ("DELETE", "/organizations/{organization_id}/tenants/{tenant_id}"): "tenant.archived",
    ("POST", "/broadcast"): "broadcast.sent",
    ("POST", "/tasks/{task_name}/run"): "task.run_requested",
    ("POST", "/help-articles"): "help_article.created",
    ("PATCH", "/help-articles/{article_id}"): "help_article.updated",
    ("DELETE", "/help-articles/{article_id}"): "help_article.deleted",
    ("POST", "/changelog-entries"): "changelog_entry.created",
    ("PATCH", "/changelog-entries/{entry_id}"): "changelog_entry.updated",
    ("DELETE", "/changelog-entries/{entry_id}"): "changelog_entry.deleted",
    ("POST", "/breaches"): "security_breach.reported",
    ("POST", "/breaches/{breach_id}/advance"): "security_breach.investigating",
    ("POST", "/breaches/{breach_id}/notify-customers"): "security_breach.customers_notified",
}


# POST routes that only answer a question: they take a body, so they cannot be GETs.
READ_ONLY_POSTS = {("POST", "/organizations/{organization_id}/subscription-payments/preview")}


def test_every_changing_admin_route_has_an_expected_audit_action() -> None:
    routes = {
        (method, route.path)
        for route in internal.router.routes
        for method in route.methods
        if method in {"POST", "PUT", "PATCH", "DELETE"}
    }
    assert routes - READ_ONLY_POSTS == set(ADMIN_AUDIT_ACTIONS)


# ------------------------------------------------------------------ helpers


async def _staff(db: AsyncSession, actor: Actor) -> Actor:
    await make_platform_staff(db, actor)
    return actor


async def _row(db: AsyncSession, action: str, staff: Actor, organization_id: str) -> AuditLog:
    """The one entry this staff member wrote for `action` in that organisation."""
    rows = list(
        await db.scalars(
            select(AuditLog).where(
                AuditLog.action == action,
                AuditLog.user_id == uuid.UUID(staff.user["id"]),
                AuditLog.organization_id == uuid.UUID(organization_id),
            )
        )
    )
    assert len(rows) == 1, f"{action}: expected one entry, found {len(rows)}"
    return rows[0]


def _text(row: AuditLog) -> str:
    return json.dumps([row.summary, row.changes])


# -------------------------------------------------------------------- users


async def test_disabling_and_enabling_a_user_is_logged(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    url = f"/api/v1/internal/users/{other_owner.user['id']}/toggle-active"
    org = other_owner.user["organization_id"]

    assert (await staff.patch(url)).status_code == 200
    await _row(db, "user.disabled", staff, org)
    assert (await staff.patch(url)).status_code == 200
    await _row(db, "user.enabled", staff, org)


async def test_staff_cannot_disable_their_own_account(owner: Actor, db) -> None:
    staff = await _staff(db, owner)

    response = await staff.patch(f"/api/v1/internal/users/{staff.user['id']}/toggle-active")

    assert response.status_code == 409
    user = await db.get(User, uuid.UUID(staff.user["id"]))
    await db.refresh(user)
    assert user.is_active is True


async def test_a_password_reset_link_is_logged_without_the_link(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)

    response = await staff.post(f"/api/v1/internal/users/{other_owner.user['id']}/reset-password")
    assert response.status_code == 200, response.text
    reset_url = response.json()["reset_url"]

    row = await _row(db, "user.password_reset_link_issued", staff, other_owner.user["organization_id"])
    assert reset_url not in _text(row)
    assert reset_url.split("token=")[1] not in _text(row)


async def test_revoking_sessions_is_logged(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)

    response = await staff.post(f"/api/v1/internal/users/{other_owner.user['id']}/revoke-sessions")

    assert response.status_code == 200, response.text
    await _row(db, "user.sessions_revoked", staff, other_owner.user["organization_id"])


async def test_starting_to_view_as_a_user_is_logged(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)

    response = await staff.post(
        f"/api/v1/internal/users/{other_owner.user['id']}/impersonate",
        json={"reason": "Support call about arrears"},
    )

    assert response.status_code == 200, response.text
    await _row(db, "user.impersonated", staff, other_owner.user["organization_id"])


# ------------------------------------------------------------ organisations


async def test_acknowledging_an_alert_is_logged_once(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = other_owner.user["organization_id"]
    alert = CustomerSuccessAlert(organization_id=uuid.UUID(org), score=10, triggered_at=datetime.now(UTC))
    db.add(alert)
    await db.commit()
    url = f"/api/v1/internal/alerts/{alert.id}/acknowledge"

    assert (await staff.post(url)).status_code == 204
    assert (await staff.post(url)).status_code == 204  # nothing changes the second time

    await _row(db, "alert.acknowledged", staff, org)


async def test_a_plan_change_records_before_and_after(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = other_owner.user["organization_id"]

    response = await staff.patch(f"/api/v1/internal/organizations/{org}/plan", json={"plan": "starter"})

    assert response.status_code == 200, response.text
    row = await _row(db, "organization.plan_changed", staff, org)
    assert row.changes["subscription_plan"] == {"from": "trial", "to": "starter"}


async def test_creating_an_organisation_is_logged_without_the_password(owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    suffix = unique_suffix()

    response = await staff.post(
        "/api/v1/internal/organizations",
        json={
            "name": f"Concierge {suffix}",
            "owner_full_name": "Mary Atieno",
            "owner_email": f"mary-{suffix}@example.com",
            "owner_phone": unique_phone(),
        },
    )

    assert response.status_code == 201, response.text
    row = await _row(db, "organization.created", staff, response.json()["id"])
    assert response.json()["temp_password"] not in _text(row)


async def test_suspending_and_reactivating_are_logged(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = other_owner.user["organization_id"]

    suspended = await staff.post(
        f"/api/v1/internal/organizations/{org}/suspend",
        json={"reason": "Unpaid for two months", "notify_account": False},
    )
    assert suspended.status_code == 200, suspended.text
    await _row(db, "organization.suspended", staff, org)

    reactivated = await staff.post(f"/api/v1/internal/organizations/{org}/reactivate")
    assert reactivated.status_code == 200, reactivated.text
    await _row(db, "organization.reactivated", staff, org)


async def test_a_long_suspension_reason_still_suspends(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = other_owner.user["organization_id"]

    response = await staff.post(
        f"/api/v1/internal/organizations/{org}/suspend",
        json={"reason": "x" * 1000, "notify_account": False},
    )

    assert response.status_code == 200, response.text
    row = await _row(db, "organization.suspended", staff, org)
    assert len(row.summary) == 512


# ---------------------------------------------------------- units and tenants


async def test_unit_changes_are_logged(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = other_owner.user["organization_id"]
    property_record = await make_property(other_owner)
    unit = await make_unit(other_owner, property_record["id"])
    base = f"/api/v1/internal/organizations/{org}/units"

    created = await staff.post(base, json={"property_id": property_record["id"], "unit_number": "B7"})
    assert created.status_code == 201, created.text
    await _row(db, "unit.created", staff, org)

    updated = await staff.patch(f"{base}/{unit['id']}", json={"unit_number": "A2"})
    assert updated.status_code == 200, updated.text
    row = await _row(db, "unit.updated", staff, org)
    assert row.changes["unit_number"] == {"from": "A1", "to": "A2"}

    archived = await staff.delete(f"{base}/{unit['id']}")
    assert archived.status_code == 204, archived.text
    await _row(db, "unit.archived", staff, org)


async def test_tenant_changes_are_logged(owner: Actor, other_owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = other_owner.user["organization_id"]
    base = f"/api/v1/internal/organizations/{org}/tenants"

    created = await staff.post(base, json={"full_name": "Peter Otieno", "phone_number": unique_phone()})
    assert created.status_code == 201, created.text
    await _row(db, "tenant.created", staff, org)
    tenant_url = f"{base}/{created.json()['id']}"

    updated = await staff.patch(tenant_url, json={"full_name": "Peter O. Otieno"})
    assert updated.status_code == 200, updated.text
    row = await _row(db, "tenant.updated", staff, org)
    assert row.changes["full_name"] == {"from": "Peter Otieno", "to": "Peter O. Otieno"}

    archived = await staff.delete(tenant_url)
    assert archived.status_code == 204, archived.text
    await _row(db, "tenant.archived", staff, org)


# ------------------------------------------------------------- platform-wide


async def test_a_broadcast_is_logged_for_the_platform(owner: Actor, db) -> None:
    staff = await _staff(db, owner)

    response = await staff.post(
        "/api/v1/internal/broadcast",
        json={
            "title": "Planned maintenance",
            "body": "RentFlow will be unavailable for ten minutes tonight.",
            "channels": ["in_app"],
            # No organisation in the test database is on this plan.
            "plan_filter": "business",
        },
    )

    assert response.status_code == 200, response.text
    row = await _row(db, "broadcast.sent", staff, staff.user["organization_id"])
    assert "Planned maintenance" in row.summary


async def test_help_article_changes_are_logged(owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = staff.user["organization_id"]
    article = {
        "slug": f"audit-{unique_suffix()}",
        "title": "Recording a payment",
        "body": "Open the tenancy and press Record payment.",
        "category": "Payments",
    }

    created = await staff.post("/api/v1/internal/help-articles", json=article)
    assert created.status_code == 201, created.text
    await _row(db, "help_article.created", staff, org)
    url = f"/api/v1/internal/help-articles/{created.json()['id']}"

    updated = await staff.patch(url, json={**article, "title": "Recording rent"})
    assert updated.status_code == 200, updated.text
    row = await _row(db, "help_article.updated", staff, org)
    assert row.changes["title"] == {"from": "Recording a payment", "to": "Recording rent"}

    deleted = await staff.delete(url)
    assert deleted.status_code == 204, deleted.text
    await _row(db, "help_article.deleted", staff, org)


async def test_changelog_changes_are_logged(owner: Actor, db) -> None:
    staff = await _staff(db, owner)
    org = staff.user["organization_id"]
    entry = {"title": "Faster reports", "body": "Reports now open in a second."}

    created = await staff.post("/api/v1/internal/changelog-entries", json=entry)
    assert created.status_code == 201, created.text
    await _row(db, "changelog_entry.created", staff, org)
    url = f"/api/v1/internal/changelog-entries/{created.json()['id']}"

    updated = await staff.patch(url, json={**entry, "title": "Much faster reports"})
    assert updated.status_code == 200, updated.text
    await _row(db, "changelog_entry.updated", staff, org)

    deleted = await staff.delete(url)
    assert deleted.status_code == 204, deleted.text
    await _row(db, "changelog_entry.deleted", staff, org)


@pytest.mark.parametrize("affects_customer", [True, False])
async def test_breach_actions_reach_the_platform_log(
    owner: Actor, other_owner: Actor, db, affects_customer: bool
) -> None:
    staff = await _staff(db, owner)
    platform = staff.user["organization_id"]
    customer = other_owner.user["organization_id"]
    affected = [customer] if affects_customer else []

    reported = await staff.post(
        "/api/v1/internal/breaches",
        json={
            "category": "lost_device",
            "severity": "low",
            "summary": "A caretaker phone with the app was lost",
            "affected_organization_ids": affected,
        },
    )
    assert reported.status_code == 201, reported.text
    url = f"/api/v1/internal/breaches/{reported.json()['id']}"

    advanced = await staff.post(f"{url}/advance", json={"new_status": "investigating"})
    assert advanced.status_code == 200, advanced.text
    told = await staff.post(f"{url}/notify-customers", json={"message": "We are looking into a lost phone."})
    assert told.status_code == 200, told.text

    for action in (
        "security_breach.reported",
        "security_breach.investigating",
        "security_breach.customers_notified",
    ):
        await _row(db, action, staff, platform)
        if affects_customer:
            await _row(db, action, staff, customer)


# ------------------------------------------------------------ scheduled tasks

TASK = "rentflow.apply_late_fees"


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict]]:
    """Capture what would have been put on the queue."""
    sent: list[tuple[str, dict]] = []

    def send_task(name: str, **options):
        sent.append((name, options))
        return SimpleNamespace(id="queued-task-id")

    monkeypatch.setattr(celery_app, "send_task", send_task)
    return sent


async def test_staff_can_re_run_a_task_and_it_is_logged(owner: Actor, db, queued) -> None:
    staff = await _staff(db, owner)

    response = await staff.post(f"/api/v1/internal/tasks/{TASK}/run")

    assert response.status_code == 200, response.text
    assert response.json() == {"task_name": TASK, "queued": True, "task_id": "queued-task-id"}
    assert queued == [(TASK, {"kwargs": {"_manual": True}})]
    row = await _row(db, "task.run_requested", staff, staff.user["organization_id"])
    assert TASK in row.summary


async def test_an_unknown_task_is_not_queued(owner: Actor, db, queued) -> None:
    staff = await _staff(db, owner)

    response = await staff.post("/api/v1/internal/tasks/rentflow.no_such_task/run")

    assert response.status_code == 404
    assert queued == []


async def test_only_staff_can_re_run_a_task(owner: Actor, queued) -> None:
    assert (await owner.post(f"/api/v1/internal/tasks/{TASK}/run")).status_code == 403
    assert (await owner.post(f"/api/v1/tasks/{TASK}/run")).status_code in {404, 405}
    assert queued == []
