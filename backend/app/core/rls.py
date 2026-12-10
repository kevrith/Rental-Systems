"""PostgreSQL Row Level Security — the second lock on multi-tenant isolation.

The application already scopes every query by `organization_id` (see
`app.api.deps`). RLS exists for the case where that fails: a missed `WHERE`
clause, a hand-written query, a future contributor's mistake. With RLS on, the
database itself refuses to return another tenant's rows.

The mechanism is a per-transaction setting, `app.current_org_id`, which the
policies compare against each row. `SET LOCAL` scopes it to the transaction, so
a pooled connection handed to the next request never carries the previous
tenant's identity.

Background workers and the M-Pesa callback legitimately operate across
organizations, so they run as the table owner, which bypasses RLS by default.
Only the dedicated application role is forced to obey it.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings

# Every tenant-owned table. `organizations` and `users` are keyed differently and
# are handled by their own policies below.
# Split by the migration that creates the tables: a migration can only build
# policies for tables that already exist when it runs.
PHASE_1_ORG_SCOPED_TABLES: Sequence[str] = (
    "properties",
    "units",
    "caretaker_assignments",
    "tenants",
    "tenancies",
    "lease_templates",
    "invoices",
    "payments",
    "receipts",
    "meter_readings",
    "maintenance_requests",
    "vacate_notices",
    "stored_files",
    "audit_logs",
    "notifications",
    "notification_preferences",
    "push_subscriptions",
    "user_sessions",
    "trusted_devices",
    "invitations",
)

PHASE_2_ORG_SCOPED_TABLES: Sequence[str] = (
    "owner_profiles",
    "disbursements",
    "inspection_reports",
    "digital_signatures",
)

# Added after the Phase 2 migration, so they carry their own policies.
# `task_runs` is deliberately absent: scheduled tasks sweep every organisation,
# so a run belongs to the platform and has no organization_id to scope by.
ETIMS_ORG_SCOPED_TABLES: Sequence[str] = (
    "etims_credentials",
    "etims_submissions",
    "lease_renewals",
)

# Phase 3 tables, added by the Sprint 13 migration.
PHASE_3_ORG_SCOPED_TABLES: Sequence[str] = (
    "vendors",
    "tenant_applications",
    "guarantors",
    "reference_checks",
    "service_charge_schemes",
    "service_charge_budgets",
    "service_charge_expenses",
    "sinking_fund_entries",
    "bulk_operations",
    "vacancy_listings",
    "inquiries",
    "data_exports",
    "compliance_items",
    "parking_bays",
    "parking_allocations",
    "amenities",
    "amenity_bookings",
    "utility_accounts",
    "rental_assets",
    "rental_agreements",
)

# Phase 4 tables, added by the Sprint 19 migration.
PHASE_4_ORG_SCOPED_TABLES: Sequence[str] = (
    "api_keys",
    "webhook_endpoints",
    "webhook_deliveries",
    # Sprint 20: onboarding, customer health, referrals, support and milestones
    # all belong to one organisation. `help_articles`, `feature_requests`,
    # `feature_votes` and `changelog_entries` are deliberately absent — like
    # `task_runs`, they are the same content for every tenant, not scoped to one.
    "onboarding_progress",
    "organization_health_scores",
    "customer_success_alerts",
    "referral_codes",
    "referrals",
    "support_requests",
    "nps_survey_prompts",
    "milestone_events",
)

# Sprint 21: scheduled monthly reports and the custom report builder.
PHASE_5_ORG_SCOPED_TABLES: Sequence[str] = (
    "report_definitions",
    "monthly_reports",
)

# Sprint 22: AI lease analysis, fraud detection and security hardening.
PHASE_6_ORG_SCOPED_TABLES: Sequence[str] = (
    "lease_analyses",
    "lease_suggestions",
    "security_events",
    "fraud_alerts",
    "fraud_suppressions",
)

# Sprint 23: property portal sync, accounting software sync, and bank statement
# reconciliation.
PHASE_7_ORG_SCOPED_TABLES: Sequence[str] = (
    "portal_connections",
    "portal_listing_syncs",
    "accounting_connections",
    "accounting_sync_records",
    "bank_statement_uploads",
    "bank_statement_entries",
)

# Sprint 25: security, privacy and compliance closeout — the caretaker visitor
# log, co-tenancy, subject access/erasure requests and WebAuthn credentials.
PHASE_8_ORG_SCOPED_TABLES: Sequence[str] = (
    "visitor_logs",
    "tenancy_co_tenants",
    "data_requests",
    "webauthn_credentials",
)

# Sprint 26: the gaps between the masterplan and what had actually been built —
# management agreements, editable message templates and demo datasets.
# `security_breaches` and `organization_encryption_keys` are deliberately
# absent. A breach routinely spans several customers and is RentFlow's own
# incident to notify on, so it is platform-level like `task_runs`; the
# encryption keys are touched only by the server's crypto path, never by a
# request-scoped query made on a tenant's behalf.
PHASE_9_ORG_SCOPED_TABLES: Sequence[str] = (
    "management_agreements",
    "communication_templates",
    "demo_datasets",
)

# Sprint 26A. `email_suppressions` is deliberately absent for the same reason
# `security_breaches` is: RentFlow sends every customer's email through one
# shared sending domain, so a bounced or complained address is suppressed
# platform-wide, not scoped to the organisation that happened to trigger it.
PHASE_10_ORG_SCOPED_TABLES: Sequence[str] = ("legal_holds",)

# Sprint 26A, item 11.
PHASE_11_ORG_SCOPED_TABLES: Sequence[str] = ("saved_views",)

# Sprint 26A, item 13 — configurable approval chains.
PHASE_12_ORG_SCOPED_TABLES: Sequence[str] = (
    "approval_rules",
    "approval_requests",
    "approval_actions",
)

# Sprint 27 — RentFlow's own subscription billing.
PHASE_13_ORG_SCOPED_TABLES: Sequence[str] = (
    "subscriptions",
    "subscription_invoices",
)

# Add-ons staff have switched on for a customer.
PHASE_14_ORG_SCOPED_TABLES: Sequence[str] = ("organization_addons",)

ORG_SCOPED_TABLES: Sequence[str] = (
    *PHASE_1_ORG_SCOPED_TABLES,
    *PHASE_2_ORG_SCOPED_TABLES,
    *ETIMS_ORG_SCOPED_TABLES,
    *PHASE_3_ORG_SCOPED_TABLES,
    *PHASE_4_ORG_SCOPED_TABLES,
    *PHASE_5_ORG_SCOPED_TABLES,
    *PHASE_6_ORG_SCOPED_TABLES,
    *PHASE_7_ORG_SCOPED_TABLES,
    *PHASE_8_ORG_SCOPED_TABLES,
    *PHASE_9_ORG_SCOPED_TABLES,
    *PHASE_10_ORG_SCOPED_TABLES,
    *PHASE_11_ORG_SCOPED_TABLES,
    *PHASE_12_ORG_SCOPED_TABLES,
    *PHASE_13_ORG_SCOPED_TABLES,
    *PHASE_14_ORG_SCOPED_TABLES,
)

SETTING = "app.current_org_id"

# `current_setting(..., true)` returns NULL rather than erroring when the value
# was never set, which is what makes "no context, no rows" work.
_ORG_MATCH = "organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid"


def enable_table_statements(tables: Sequence[str]) -> list[str]:
    """Turn on the standard `organization_id` policy for each table given.

    Separate from `enable_statements` so a later migration can cover tables that
    did not exist when the first RLS migration ran.
    """
    statements: list[str] = []
    for table in tables:
        statements.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        statements.append(
            f"""
            CREATE POLICY {table}_tenant_isolation ON {table}
            USING ({_ORG_MATCH})
            WITH CHECK ({_ORG_MATCH})
            """
        )
    return statements


def disable_table_statements(tables: Sequence[str]) -> list[str]:
    statements: list[str] = []
    for table in tables:
        statements.append(f"DROP POLICY IF EXISTS {table}_tenant_isolation ON {table}")
        statements.append(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    return statements


def enable_statements(tables: Sequence[str] = ORG_SCOPED_TABLES) -> list[str]:
    """The DDL that turns RLS on, as a list of statements.

    Defined here rather than inline in the migration so the Alembic upgrade and
    the test database build the exact same policies — a divergence between them
    would make the RLS tests meaningless.
    """
    statements: list[str] = [
        """
        CREATE OR REPLACE FUNCTION app_current_org_id() RETURNS uuid
        LANGUAGE sql STABLE AS $$
            SELECT NULLIF(current_setting('app.current_org_id', true), '')::uuid
        $$
        """
    ]

    statements.extend(enable_table_statements(tables))

    # Line items have no organization_id — they inherit isolation from their invoice.
    statements.append("ALTER TABLE invoice_line_items ENABLE ROW LEVEL SECURITY")
    statements.append(
        """
        CREATE POLICY invoice_line_items_tenant_isolation ON invoice_line_items
        USING (
            EXISTS (
                SELECT 1 FROM invoices
                WHERE invoices.id = invoice_line_items.invoice_id
                  AND invoices.organization_id = app_current_org_id()
            )
        )
        WITH CHECK (
            EXISTS (
                SELECT 1 FROM invoices
                WHERE invoices.id = invoice_line_items.invoice_id
                  AND invoices.organization_id = app_current_org_id()
            )
        )
        """
    )

    statements.append("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    statements.append(
        """
        CREATE POLICY users_tenant_isolation ON users
        USING (organization_id = app_current_org_id())
        WITH CHECK (organization_id = app_current_org_id())
        """
    )

    # Registration and the login lookup run before any org context exists, so
    # those paths depend on the table-owner bypass.
    statements.append("ALTER TABLE organizations ENABLE ROW LEVEL SECURITY")
    statements.append(
        """
        CREATE POLICY organizations_self_isolation ON organizations
        USING (id = app_current_org_id())
        WITH CHECK (id = app_current_org_id())
        """
    )

    return statements


def disable_statements(tables: Sequence[str] = ORG_SCOPED_TABLES) -> list[str]:
    statements = [
        "DROP POLICY IF EXISTS organizations_self_isolation ON organizations",
        "ALTER TABLE organizations DISABLE ROW LEVEL SECURITY",
        "DROP POLICY IF EXISTS users_tenant_isolation ON users",
        "ALTER TABLE users DISABLE ROW LEVEL SECURITY",
        "DROP POLICY IF EXISTS invoice_line_items_tenant_isolation ON invoice_line_items",
        "ALTER TABLE invoice_line_items DISABLE ROW LEVEL SECURITY",
    ]
    statements.extend(disable_table_statements(tables))
    statements.append("DROP FUNCTION IF EXISTS app_current_org_id()")
    return statements


async def enter_tenant_scope(db: AsyncSession, organization_id: uuid.UUID) -> None:
    """Bind this transaction to one organisation *and* drop to the restricted role.

    Both halves are needed. The policies compare against `app.current_org_id`,
    but a table owner bypasses them entirely — so setting the context while
    connected as the owner enforces nothing. `SET LOCAL ROLE` switches to a role
    that owns no tables, for this transaction only, which is what makes the
    policies bind.

    Doing it this way rather than with a second connection pool is deliberate.
    Plenty of legitimate work is cross-organisation — logging in (the user is
    found by email before any org is known), Safaricom's callback, Celery
    sweeps — and none of it passes through here, so all of it keeps the owner's
    reach without a separate engine or a rewrite of every `Depends(get_db)`.

    `SET LOCAL` unwinds when the transaction ends, so a pooled connection is
    never handed to the next request still wearing the restricted role.

    Skipped when `DB_APP_ROLE` is unset, which is the default for development
    and CI: `SET ROLE` to a role that does not exist would turn every
    authenticated request into a 500. Production sets it; `tests/test_rls.py`
    exercises the policies directly against a role it creates itself.
    """
    await set_org_context(db, organization_id)

    role = settings.DB_APP_ROLE
    if role:
        # The role name comes from configuration, never a request, and is
        # validated on the way in — `SET ROLE` cannot take a bind parameter.
        await db.execute(text(f"SET LOCAL ROLE {role}"))


async def set_org_context(db: AsyncSession, organization_id: uuid.UUID | None) -> None:
    """Bind this transaction to one organization.

    `set_config(..., is_local => true)` rather than `SET LOCAL` because only the
    function form accepts a bind parameter — interpolating the id into DDL-style
    SQL would be an injection surface. The `true` keeps it transaction-scoped, so
    a connection returned to the pool cannot leak tenant identity into whatever
    request borrows it next.
    """
    await db.execute(
        text("SELECT set_config(:setting, :value, true)"),
        {"setting": SETTING, "value": str(organization_id) if organization_id else ""},
    )


async def clear_org_context(db: AsyncSession) -> None:
    await db.execute(text("SELECT set_config(:setting, '', true)"), {"setting": SETTING})
