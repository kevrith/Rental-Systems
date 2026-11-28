# Open Maintenance on the Home Screen Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Keep open maintenance jobs in front of landlords, managers and caretakers until the work is done, and let them hand a job to the plumber from their own phone.

**Architecture:** One new read endpoint returns the counts and the top five open jobs. One React card renders it on three screens. A new alert reaches the property's caretakers, and two links on the job page open WhatsApp or SMS. No database migration.

**Tech Stack:** FastAPI, SQLAlchemy async, pytest (needs the local Postgres); React 19, React Query, Vitest with Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-28-dashboard-open-maintenance-design.md`

## Global Constraints

- Open means `OPEN_STATUSES`: submitted, under_review, approved, assigned, in_progress. "New" means submitted.
- Order: emergencies, then overdue, then urgent, then routine; within a group the longest waiting first.
- Five rows, with totals that count every open job.
- Caretakers see only their assigned properties. Owner-portal users are refused by the new endpoint.
- Icons come from `lucide-react`. No emojis.
- No hardcoded secrets or passwords, in tests too (use `fresh_password()`).
- Work on `main`; no new branch. No `Co-Authored-By` or any Claude attribution in commits. Do not push without Kelvin's go-ahead.
- Do not add `frontend/test-results/` or the unrelated staff-admin-area spec to any commit.
- Out of scope: plumber login, new statuses, approval permissions, tenant portal, and the existing endpoints' owner-portal access.

## Review Focus

1. Vendor phone typed as `0712 345 678`: the links must use `+254712345678` (Task 4).
2. A job title containing `&`, `#` or a new line: the message must arrive whole (Task 4).
3. A refresh fails after the card showed nothing open: an error must show, not a blank space (Task 3).
4. A caretaker with no assigned property: zero jobs, never the whole organisation (Task 1).
5. A tenant reports from the portal: the property's caretaker is still alerted (Task 2).

---

### Task 1: Open-maintenance summary endpoint

**Files:**
- Modify: `backend/app/schemas/operations.py` (after `MaintenanceDetail`)
- Modify: `backend/app/services/operations_service.py` (after `list_maintenance_requests`)
- Modify: `backend/app/api/v1/endpoints/operations.py` (maintenance section; the route must be declared above `/{request_id}`)
- Create: `backend/tests/test_open_maintenance.py`
- Commit also: the spec and this plan

**Interfaces:**
- Produces: `GET /api/v1/maintenance/open-summary` returning `OpenMaintenanceSummary { open_count: int, new_count: int, items: list[OpenMaintenanceRow] }`
- `OpenMaintenanceRow { id: UUID, title: str, unit_number: str, property_name: str, priority: MaintenancePriority, status: MaintenanceStatus, is_overdue: bool, created_at: datetime }`
- `operations_service.open_maintenance_summary(db: AsyncSession, context: OrgContext, *, limit: int = 5) -> OpenMaintenanceSummary`

- [ ] **Step 1: Write the failing tests**

Reuse `make_request` (`tests/test_maintenance.py`), `occupied_unit` (`tests/test_operations.py`), `make_property`, `make_unit` (`tests/test_portfolio.py`) and `_caretaker(owner, client, db, property_ids)` (`tests/test_otp_handover.py`, returns `(Actor, email, password)`). Set statuses, `is_overdue` and `created_at` with direct `update()` statements.

```python
URL = "/api/v1/maintenance/open-summary"

async def test_only_unfinished_jobs_are_counted_and_submitted_ones_are_new(owner, db):
    # one request in each MaintenanceStatus
    assert body["open_count"] == 5
    assert body["new_count"] == 1
    assert {row["status"] for row in body["items"]} == {s.value for s in OPEN_STATUSES}

async def test_emergencies_then_overdue_then_urgent_then_oldest_routine(owner, db):
    # created newest-to-oldest so insertion order cannot pass by accident
    assert [row["title"] for row in body["items"]] == [
        "emergency", "overdue routine", "urgent", "old routine", "new routine",
    ]

async def test_five_rows_but_totals_count_everything(owner):
    # seven submitted requests
    assert (len(body["items"]), body["open_count"], body["new_count"]) == (5, 7, 7)

async def test_another_organisation_sees_nothing(owner, other_owner):
    assert body == {"open_count": 0, "new_count": 0, "items": []}

async def test_a_caretaker_sees_only_assigned_properties(owner, client, db):
    # one job on property A (assigned), one on property B
    assert body["open_count"] == 1
    assert body["items"][0]["property_name"] == "Property A"

async def test_a_caretaker_with_no_property_sees_nothing(owner, client, db):
    assert body["open_count"] == 0 and body["items"] == []

async def test_an_owner_portal_user_is_refused(owner, client, db):
    # make a second user, then set its role to UserRole.OWNER_PORTAL_USER in the database
    assert response.status_code == 403
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd backend && source .venv/bin/activate && pytest tests/test_open_maintenance.py -q`
Expected: FAIL, because `open-summary` is read as a request id (422).

- [ ] **Step 3: Implement the schemas, service function and route**

- The service joins `Unit` and `Property` in one query, with no per-row lookups. Scope by `context.organization_id` and `accessible_property_ids`. Order with a SQL `case` (emergency 0, overdue 1, urgent 2, else 3), then `created_at` ascending. Counts come from the same filters without the limit.
- The route is `open_summary`, using `require(Permission.MAINTENANCE_VIEW)`; if `context.role in READ_ONLY_ROLES`, raise 403.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_open_maintenance.py tests/test_maintenance.py -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add docs/superpowers/specs/2026-11-28-dashboard-open-maintenance-design.md \
  docs/superpowers/plans/2026-11-28-dashboard-open-maintenance.md \
  backend/app backend/tests/test_open_maintenance.py
git commit -m "feat: add an open-maintenance summary for home screens"
```

### Task 2: Alert the property's caretakers

**Files:**
- Modify: `backend/app/services/operations_service.py` (`create_maintenance_request`, next to `_alert_owners_of_maintenance`)
- Test: `backend/tests/test_open_maintenance.py`

**Interfaces:**
- Produces: `_alert_caretakers_of_maintenance(db, context, record, unit, reporter: str) -> None`

- [ ] **Step 1: Write the failing tests**

Query `Notification` rows with `notification_type == NotificationType.MAINTENANCE_SUBMITTED` for the caretaker's `user_id`. Use `setup_portal` (`tests/test_operations.py`) for the tenant case.

```python
async def test_the_assigned_caretaker_is_alerted_in_app_and_by_push(owner, client, db):
    assert {n.channel for n in rows} == {NotificationChannel.IN_APP, NotificationChannel.PUSH}
    assert all(n.title == "New maintenance request" for n in rows)

async def test_a_caretaker_of_another_property_is_not_alerted(owner, client, db):
    assert rows == []

async def test_a_caretaker_is_not_alerted_about_their_own_report(owner, client, db):
    assert rows == []

async def test_a_tenants_portal_report_reaches_the_caretaker(owner, client, db):
    assert rows
```

- [ ] **Step 2: Run them and watch them fail**

Run: `pytest tests/test_open_maintenance.py -q -k "alert or caretaker"`
Expected: the first and last FAIL with no rows.

- [ ] **Step 3: Implement `_alert_caretakers_of_maintenance`**

Recipients are active, non-deleted caretaker users with an active `CaretakerAssignment` for `unit.property_id`, except the reporter (`record.reported_by_user_id`). Title, body, link and entity match the owner alert, including the emergency wording. Channels are `PUSH` and `IN_APP` only.

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_open_maintenance.py tests/test_operations.py tests/test_maintenance.py -q`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/operations_service.py backend/tests/test_open_maintenance.py
git commit -m "feat: alert assigned caretakers to new maintenance requests"
```

### Task 3: The card on all three home screens

**Files:**
- Modify: `frontend/src/api/types.ts`, `frontend/src/api/index.ts` (`maintenanceApi`), `frontend/src/lib/query-client.ts`
- Create: `frontend/src/features/maintenance/OpenMaintenanceCard.tsx` and `OpenMaintenanceCard.test.tsx`
- Modify: `frontend/src/features/dashboard/DashboardPage.tsx`, `frontend/src/features/agency/AgencyDashboardPage.tsx`, `frontend/src/features/caretaker/CaretakerHomePage.tsx`

**Interfaces:**
- Consumes: Task 1's response
- Produces: types `OpenMaintenanceRow`, `OpenMaintenanceSummary` (same field names as the API); `maintenanceApi.openSummary()`; `queryKeys.openMaintenance = ['maintenance', 'open-summary']`; `OpenMaintenanceCard({ showWhenEmpty?: boolean; className?: string })`

- [ ] **Step 1: Write the failing tests**

Mock `maintenanceApi.openSummary` from `@/api`; render inside `QueryClientProvider` (retry off) and `MemoryRouter`; set `useAuthStore` user permissions per case.

```tsx
it('shows the counts, rows and links', async () => {
  expect(await screen.findByText('Maintenance: 3 open, 1 new')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'View all' })).toHaveAttribute('href', '/maintenance')
  expect(screen.getByRole('link', { name: /burst pipe/i })).toHaveAttribute('href', '/maintenance/r1')
})
it('marks an overdue job as Overdue', ...)            // getByText('Overdue')
it('renders nothing when nothing is open', ...)       // container is empty after the query resolves
it('says Nothing outstanding when showWhenEmpty', ...) // getByText('Nothing outstanding')
it('shows an error when loading fails', ...)          // findByText('Could not load open maintenance')
it('shows an error when a refresh fails after an empty result', ...)
  // resolve empty, then reject, then client.refetchQueries(); same error text
it('neither fetches nor renders without maintenance:view', ...) // openSummary not called
```

- [ ] **Step 2: Run them and watch them fail**

Run: `cd frontend && npx vitest run src/features/maintenance/OpenMaintenanceCard.test.tsx`
Expected: FAIL, component not found.

- [ ] **Step 3: Implement the type, API call, query key and card**

- Refetch every 60 seconds. The `['maintenance']` key prefix already makes existing mutations refresh it.
- Header `Maintenance: {open_count} open, {new_count} new`. Each row is one link: priority badge (`PRIORITY_TONE`), title, `Unit {unit_number} · {property_name}`, status badge (`MAINTENANCE_STATUS_TONE`), then `Overdue` in danger colour or `relative(created_at)`. Touch target (`data-touch-target`), truncating cleanly at 375px, with `dark:` classes as in `DashboardPage`.
- Error alert when the query has failed and there is no data or the data has nothing open; otherwise keep showing the last rows. Skeleton while loading only when `showWhenEmpty`.

- [ ] **Step 4: Place it**

- `DashboardPage`: below `PhoneVerificationBanner`, outside the `canSeeFinancials` block.
- `AgencyDashboardPage`: directly below `PageHeader` in the loaded state.
- `CaretakerHomePage`: directly below `PageHeader`, above the quick actions, with `showWhenEmpty`. Remove the old "Open maintenance" card and its unused imports, and update the component's doc comment. Leave `open_maintenance` in the API.

- [ ] **Step 5: Run tests and type check**

Run: `npx vitest run && npx tsc -b --noEmit`
Expected: all PASS, no type errors.

- [ ] **Step 6: Commit**

```bash
git add frontend/src
git commit -m "feat: show open maintenance on the dashboard, agency and caretaker screens"
```

### Task 4: Send the job to the plumber by WhatsApp or SMS

**Files:**
- Modify: `frontend/src/lib/handover.ts`, `frontend/src/lib/handover.test.ts`
- Create: `frontend/src/features/maintenance/PlumberHandoff.tsx` and `PlumberHandoff.test.tsx`
- Modify: `frontend/src/features/maintenance/MaintenanceDetailPage.tsx` (inside the "Assigned contractor" card)

**Interfaces:**
- Consumes: existing `whatsappUrl(phone, message)`, `smsUrl(phone, message)`
- Produces: `internationalPhone(phone: string): string` and `vendorJobMessage(record: MaintenanceRequest): string` in `lib/handover.ts`; `PlumberHandoff({ record }: { record: MaintenanceRequest })`

- [ ] **Step 1: Write the failing tests**

`internationalPhone` follows `normalize_phone` in `backend/app/services/notifications.py`.

```ts
expect(internationalPhone('0712 345 678')).toBe('+254712345678')
expect(internationalPhone('712345678')).toBe('+254712345678')
expect(internationalPhone('254712345678')).toBe('+254712345678')
expect(internationalPhone('+254 712-345-678')).toBe('+254712345678')
expect(internationalPhone('+44 7700 900123')).toBe('+447700900123')

expect(vendorJobMessage(record)).toBe(
  'Job MNT-0001: Burst pipe. Kilimani Heights, unit B4. Priority: emergency. Please complete by 30 Nov 2026.',
)
// expected_completion_date: null -> ends 'Priority: emergency.'
```

```tsx
it.each(['assigned', 'in_progress'])('offers both links when %s', ...)
  // link 'WhatsApp' href === `https://wa.me/254712345678?text=${encodeURIComponent(message)}`
  // link 'SMS' href === `sms:+254712345678?body=${encodeURIComponent(message)}`
it('keeps a title with &, # and a new line whole', ...)  // decoded text param equals the message
it.each(['approved', 'completed', 'closed'])('renders nothing when %s', ...)
it('renders nothing without a vendor', ...)
it('renders nothing without maintenance:create', ...)
```

- [ ] **Step 2: Run them and watch them fail**

Run: `npx vitest run src/lib/handover.test.ts src/features/maintenance/PlumberHandoff.test.tsx`
Expected: FAIL, not defined.

- [ ] **Step 3: Implement**

Show `Send the job to {vendor.name} from your phone` with two link buttons labelled `WhatsApp` and `SMS` (lucide icons, `linkButtonClass`, WhatsApp opening in a new tab). The due date uses `shortDate`; leave out any part of the message that is missing.

- [ ] **Step 4: Run all gates**

Run the `gates` skill (ruff, mypy, pytest, tsc, oxlint, build).
Expected: all green, with only the pre-existing oxlint warnings.

- [ ] **Step 5: Check in the running app**

At 375px and desktop width: report a job, confirm it appears on the landlord, agency and caretaker screens, assign a vendor and check both links, complete the job and confirm it leaves the card.

- [ ] **Step 6: Commit**

```bash
git add frontend/src
git commit -m "feat: send an assigned job to the plumber from your own phone"
```
