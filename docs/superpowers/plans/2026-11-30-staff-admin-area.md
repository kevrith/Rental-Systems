# Staff Admin Area Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Platform staff get their own admin area with a read-only "view as customer", a full audit trail and a required passkey.

**Architecture:** Server rules live in `api/deps.py` (view-as is read-only; the admin gate needs a passkey-verified session). The front end gets an `AdminShell` with a URL per section. "View as" stores the customer session in `sessionStorage` and reloads the page, so every existing screen works unchanged and the staff session is never overwritten.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, Postgres, Redis, `webauthn`; React 19, React Router 7, TanStack Query, Zustand, Vitest + MSW.

**Spec:** `docs/superpowers/specs/2026-11-28-staff-admin-area-design.md`

## Global Constraints

- Work on `main`. No branches or worktrees. Commit only if Kelvin has said so for this run. Never push without asking: a push to `main` auto-deploys and runs migrations.
- No `Co-Authored-By` or any Claude attribution in commit messages.
- The repository is public. Do not commit this plan or the spec until Task 8 is deployed; they describe weaknesses that are still open.
- Other sessions may share this tree: stage explicit paths; never `checkout`, `restore`, `stash` or `reset`.
- Backend tests must not touch the live bucket. Every `pytest` below means:
  `cd backend && source .venv/bin/activate && R2_ACCOUNT_ID= R2_ACCESS_KEY_ID= R2_SECRET_ACCESS_KEY= R2_BUCKET= R2_ENDPOINT_URL= pytest`
- No real secrets in any file. Tests use `TEST_PASSWORD` / `fresh_password()` from `tests/conftest.py`.
- No emojis; icons come from `lucide-react`. Admin screens are light theme, using the tokens in `index.css`, and work at 375px wide.
- Audit entries never contain reset links, temporary passwords or tokens. `AuditLog.action` is 64 characters, `summary` 512.
- Tasks 7 and 8 deploy together. Tasks 1 to 4 can each deploy alone.

## Review Focus

1. A suspension reason, help title or view-as reason too long for the audit summary: the action still succeeds, summary cut to 512 (Task 2).
2. Viewing as a user whose organisation is suspended: refused up front with a message saying so (Task 4).
3. Timeout, logout or an expired token in a view tab: only the view ends; the staff session in `localStorage` is byte-for-byte unchanged (Task 6).
4. Actions waiting in the offline queue when a view tab is open: not replayed with the customer's token and not marked failed (Task 6).
5. Staff on a browser or address where passkeys cannot work: a message that says what to do, not an empty screen (Task 8).

---

### Task 1: A passkey must belong to the account signing in

Live bug, independent of everything else: `verify_login_assertion` accepts any registered credential.

**Files:**
- Create: `backend/tests/webauthn_helpers.py` (move `SoftAuthenticator` and `_b64url` here from `tests/test_sprint25.py`; import them back there)
- Modify: `backend/app/services/webauthn_service.py` (`verify_login_assertion`), `backend/app/services/auth_service.py` (`complete_login_with_webauthn`)
- Test: `backend/tests/test_passkey_ownership.py`

**Interfaces:**
- Produces: `verify_login_assertion(db, login_challenge_token: str, credential: dict, user: User) -> None`; `tests.webauthn_helpers.register_passkey(actor, authenticator) -> str` (returns the credential row id); `tests.webauthn_helpers.assert_passkey(authenticator, options_json: str) -> dict`.

- [ ] **Step 1: Write the failing test**

```python
async def test_another_accounts_passkey_cannot_finish_a_login(owner, other_owner, client):
    victim_key, outsider_key = SoftAuthenticator(), SoftAuthenticator()
    await register_passkey(owner, victim_key)
    await register_passkey(other_owner, outsider_key)
    challenge = (await client.post("/api/v1/auth/login",
        json={"email": owner.user["email"], "password": TEST_PASSWORD})).json()

    response = await client.post("/api/v1/auth/login/verify-webauthn", json={
        "challenge_token": challenge["challenge_token"],
        "credential": assert_passkey(outsider_key, challenge["webauthn_options"]),
    })

    assert response.status_code == 401
    assert response.json()["detail"] == "Passkey not recognised"
```

- [ ] **Step 2:** `pytest tests/test_passkey_ownership.py -q` fails with `assert 200 == 401`.
- [ ] **Step 3:** Pass the challenge's user into `verify_login_assertion`; treat `record.user_id != user.id` exactly like an unknown credential (delete the Redis challenge, same 401).
- [ ] **Step 4:** `pytest tests/test_passkey_ownership.py tests/test_sprint25.py -q` passes.
- [ ] **Step 5: Commit** `fix: require a login passkey to belong to the account`

---

### Task 2: Audit every change made from the admin area

**Files:**
- Modify: `backend/app/api/v1/endpoints/internal.py`, `backend/app/services/breach_service.py` (`_audit`), `backend/app/services/audit_service.py` (`record` cuts `summary` to 512)
- Test: `backend/tests/test_admin_audit.py`

**Interfaces:**
- Produces: `ADMIN_AUDIT_ACTIONS: dict[tuple[str, str], str]` in the test file, keyed by `(method, route path)`.

| Route under `/internal` | Action | Logged in |
|---|---|---|
| `PATCH /users/{user_id}/toggle-active` | `user.disabled` or `user.enabled` | customer |
| `POST /users/{user_id}/reset-password` | `user.password_reset_link_issued` | customer |
| `POST /users/{user_id}/revoke-sessions` | `user.sessions_revoked` | customer |
| `POST /users/{user_id}/impersonate` | `user.impersonated` (exists) | customer |
| `POST /alerts/{alert_id}/acknowledge` | `alert.acknowledged` (only when it changes) | customer |
| `PATCH /organizations/{organization_id}/plan` | `organization.plan_changed` | customer |
| `POST /organizations` | `organization.created` | new customer |
| `POST .../suspend`, `.../reactivate` | `organization.suspended`, `.reactivated` (exist) | customer |
| `POST/PATCH/DELETE .../units[/{unit_id}]` | `unit.created`, `.updated`, `.archived` | customer |
| `POST/PATCH/DELETE .../tenants[/{tenant_id}]` | `tenant.created`, `.updated`, `.archived` | customer |
| `POST /broadcast` | `broadcast.sent` | platform |
| `POST/PATCH/DELETE /help-articles[/{article_id}]` | `help_article.created`, `.updated`, `.deleted` | platform |
| `POST/PATCH/DELETE /changelog-entries[/{entry_id}]` | `changelog_entry.created`, `.updated`, `.deleted` | platform |
| `POST /breaches`, `/{id}/advance`, `/{id}/notify-customers` | `security_breach.*` (exist) | affected customers **and** platform |

"Platform" means `staff.organization_id`.

- [ ] **Step 1: Write the failing tests**

```python
def test_every_changing_admin_route_has_an_expected_audit_action():
    routes = {(m, r.path) for r in internal.router.routes for m in r.methods
              if m in {"POST", "PUT", "PATCH", "DELETE"}}
    assert routes == set(ADMIN_AUDIT_ACTIONS)
```

Plus one behaviour test per row of the table, using `make_platform_staff` from `tests/test_customer_success.py` and `other_owner` as the customer. Each asserts one `AuditLog` row with that action, `user_id == staff.id` and the organisation in the "Logged in" column. These also assert:

```python
# edits carry before and after
assert row.changes["unit_number"] == {"from": "A1", "to": "A2"}
assert row.changes["subscription_plan"] == {"from": "SubscriptionPlan.TRIAL", "to": "SubscriptionPlan.STARTER"}
# secrets are not recorded
assert reset_url not in json.dumps([row.summary, row.changes])
assert temp_password not in json.dumps([row.summary, row.changes])

async def test_staff_cannot_disable_their_own_account(owner, db):
    ...
    assert response.status_code == 409

async def test_a_long_suspension_reason_still_suspends(owner, other_owner, db):
    response = await owner.post(url, json={"reason": "x" * 1000, "notify_account": False})
    assert response.status_code == 200
    assert len(row.summary) == 512
```

If `audit_service._plain` renders enums differently, assert what it renders; `.value` strings are preferred, so pass `.value` into `diff`.

- [ ] **Step 2:** `pytest tests/test_admin_audit.py -q` fails: missing rows, 200 on self-disable, database error on the long reason.
- [ ] **Step 3:** Add `request: Request` to each handler and call `audit_service.record` **before** the commit that saves the change, so both land together. `help_service`, `changelog_service`, `referral_service.handle_plan_upgraded` and `notification_service` paths commit internally, so record before calling them (for creates, `entity_id` may be `None`; name the title or slug in the summary). Use `audit_service.diff` for edits. In `breach_service._audit`, also write to `actor.organization_id` when an actor is given and it is not already in the affected list.
- [ ] **Step 4:** `pytest tests/test_admin_audit.py tests/test_sprint26.py tests/test_customer_success.py -q` passes.
- [ ] **Step 5: Commit** `feat: audit every change made from the admin area`

---

### Task 3: Move task re-runs under the admin area

**Files:**
- Modify: `backend/app/api/v1/endpoints/internal.py`, `backend/app/api/v1/endpoints/tasks.py` (delete `run_task_now`, fix the module docstring), `backend/tests/test_phase2.py` (replace `test_only_a_system_admin_can_re_run_a_task`), `frontend/src/api/index.ts` (delete `tasksApi.run`, add `internalApi.runTask`), `frontend/src/features/internal/tabs/TaskRunnerTab.tsx`, `frontend/src/features/automation/TaskMonitorPage.tsx` (remove the run button and `isSystemAdmin`)
- Test: `backend/tests/test_admin_audit.py`

**Interfaces:**
- Produces: `POST /api/v1/internal/tasks/{task_name}/run` returning `{task_name, queued, task_id}`; `internalApi.runTask(taskName: string)`.

- [ ] **Step 1: Write the failing tests** (patch `celery_app.send_task` to return an object with `.id`)

```python
# staff: 200, send_task called with ("rentflow.apply_late_fees", kwargs={"_manual": True}),
#        audit action "task.run_requested" in the platform organisation, name in the summary
# unknown task name: 404, send_task not called
# non-staff owner: 403
# old route: assert (await owner.post("/api/v1/tasks/rentflow.apply_late_fees/run")).status_code in {404, 405}
```

Add `("POST", "/tasks/{task_name}/run"): "task.run_requested"` to `ADMIN_AUDIT_ACTIONS`.

- [ ] **Step 2:** Run both test files; they fail with 404 on the new route.
- [ ] **Step 3:** Move the handler, gated by `require_platform_staff`, keeping the known-task check; update the front end.
- [ ] **Step 4:** `pytest tests/test_admin_audit.py tests/test_phase2.py -q` and `cd frontend && npx tsc -b --noEmit` pass.
- [ ] **Step 5: Commit** `feat: re-run scheduled tasks from the admin area only`

---

### Task 4: Server rules for "view as"

**Files:**
- Modify: `backend/app/api/deps.py` (`get_current_user`, `require_platform_staff`), `backend/app/api/v1/endpoints/internal.py` (`impersonate_user`)
- Test: `backend/tests/test_view_as.py`

**Interfaces:**
- Produces: `POST /internal/users/{user_id}/impersonate` with body `{"reason": str}` (5 to 300 characters), returning `{access_token, expires_in: 1800, target_user, organization_name}`. A request with such a token and any method other than `GET`, `HEAD`, `OPTIONS` gets 403 `"Viewing as a customer is read-only"`.

- [ ] **Step 1: Write the failing tests**

```python
# GET /api/v1/auth/me with the view token            -> 200, id == target
# GET /api/v1/properties                              -> 200
# POST /api/v1/properties, PATCH /api/v1/auth/me,
#   DELETE /api/v1/auth/sessions/{id}, POST /api/v1/auth/logout  -> 403, detail as above, nothing changed
# staff member disabled or is_platform_staff=False after issuing -> 401
# view token on GET /api/v1/internal/users, even if the target is later made staff -> 403
# impersonate a disabled user -> 400; any is_platform_staff user -> 403
# impersonate a user in a suspended organisation -> 409, "suspended" in detail
# missing or 4-character reason -> 422
# audit row in the target's organisation: action "user.impersonated", the reason in summary
# decoded token has no "sid" and exp - iat == 1800
```

- [ ] **Step 2:** `pytest tests/test_view_as.py -q` fails (writes succeed today).
- [ ] **Step 3:** In `get_current_user(request: Request, ...)`, when the payload has `impersonated_by`: refuse the method first, then load that staff user and require active, not deleted, `is_platform_staff` (else 401). `require_platform_staff` refuses any token carrying `impersonated_by`. Refuse targets on `is_platform_staff`, not on role.
- [ ] **Step 4:** `pytest tests/test_view_as.py tests/test_admin_audit.py -q` passes.
- [ ] **Step 5: Commit** `feat: make viewing as a customer read-only`

Known limit to report to Kelvin, not to fix here: some `GET` routes do automatic upkeep (creating a referral code or onboarding row, refreshing tenancy statuses, checking a pending payment, clearing records of missing files), so opening those screens in a view can still write that upkeep.

---

### Task 5: Admin layout and routing

**Files:**
- Create: `frontend/src/components/layout/AdminShell.tsx`, `frontend/src/features/internal/AdminPage.tsx`, `frontend/src/features/internal/AdminAccountPage.tsx`
- Modify: `frontend/src/App.tsx`, `frontend/src/components/ProtectedRoute.tsx`, `frontend/src/pages/HomeRedirect.tsx`, `frontend/src/components/layout/AppShell.tsx` (delete `STAFF_ONLY_SECTION`)
- Delete: `features/internal/SuperAdminDashboard.tsx`, `features/internal/tabs/ContentTab.tsx` (it only re-exports `InternalContentPage`)
- Test: `frontend/src/components/ProtectedRoute.test.tsx`, `frontend/src/components/layout/AdminShell.test.tsx`

**Interfaces:**
- Produces: `AdminShell()` (renders `<Outlet />`); `AdminPage({ title, description, children })`.

Routes, in their own `<ProtectedRoute requirePlatformStaff>` block outside `STAFF_ROLES` and `AppShell`:

| Path | Sidebar label | Screen |
|---|---|---|
| `/internal` | Overview | `OverviewTab` |
| `/internal/organizations` | Organisations | `OrganizationsTab` |
| `/internal/users` | Users | `UsersTab` |
| `/internal/health` | Customer health | `CustomerHealthPage` |
| `/internal/content` | Content | `InternalContentPage` |
| `/internal/broadcast` | Broadcast | `BroadcastTab` |
| `/internal/breaches` | Breach register | `BreachRegisterTab` |
| `/internal/audit` | Audit log | `AuditLogTab` |
| `/internal/tasks` | Task runner | `TaskRunnerTab` |
| `/internal/account` | My account | `ProfileSettings`, `SecuritySettings`, `SessionsSettings` |
| `/internal/notifications` | (bell) | `NotificationsPage` |

The shell: heading "RentFlow - Platform administration", one sidebar (a drawer on phones), bell, "Log out", `useInactivityLogout`. It does **not** render `OnboardingWizard`, `NpsPopup`, `MilestoneCelebration`, `TrialBanner`, `CommandPalette`, `ChangelogWidget`, `HelpPanel` or `SyncIndicator`. Keep the nav list as one array so later work can add sections. Banner text: "Staff only. Changes are audited".

- [ ] **Step 1: Write the failing tests**

```tsx
// ProtectedRoute, staff = {...user, is_platform_staff: true}
// allowRoles block + staff        -> renders "Admin home" (route /internal)
// allowRoles={['tenant']} + staff -> renders "Admin home"
// requirePlatformStaff + customer -> renders "Dashboard"
// AdminShell
expect(screen.getAllByRole('navigation')).toHaveLength(1)
for (const label of ['Overview', 'Organisations', 'Users', 'Customer health', 'Content',
  'Broadcast', 'Breach register', 'Audit log', 'Task runner', 'My account'])
  expect(screen.getByRole('link', { name: label })).toBeInTheDocument()
expect(screen.queryByRole('link', { name: /tenants|payments|properties/i })).toBeNull()
```

- [ ] **Step 2:** `npx vitest run src/components` fails.
- [ ] **Step 3:** Build it. Redirect rule in `ProtectedRoute`: `allowRoles && current?.is_platform_staff` goes to `/internal`. `HomeRedirect` sends staff to `/internal`. Wrap each reused tab in `AdminPage` so every screen has a title.
- [ ] **Step 4:** `npx vitest run && npx tsc -b --noEmit && npx oxlint && npm run build` pass.
- [ ] **Step 5: Commit** `feat: give platform staff their own admin layout`

---

### Task 6: "View as" button and banner

**Files:**
- Create: `frontend/src/lib/view-as.ts`, `frontend/src/components/ViewAsBanner.tsx`
- Modify: `store/auth-store.ts`, `lib/api-client.ts`, `lib/offline-queue.ts`, `hooks/use-offline-queue.ts` (`submitOrQueue`), `api/index.ts`, `features/internal/tabs/UsersTab.tsx`, `components/layout/AppShell.tsx`, `features/portal/PortalShell.tsx`
- Test: `frontend/src/lib/view-as.test.ts`, `lib/api-client.test.ts`, `lib/offline-queue.test.ts`

**Interfaces:**
- Consumes: Task 4's response.
- Produces:

```ts
export const VIEW_AS_KEY = 'rentflow-view-as' // sessionStorage: {userName, organizationName}
export function getViewAs(): { userName: string; organizationName: string } | null
export function startViewAs(r: { access_token: string; target_user: { full_name: string; role: string }; organization_name: string }): void
export function endViewAs(): void
// internalApi.impersonateUser(id: string, reason: string)
```

How it holds the session:
- `startViewAs` writes `VIEW_AS_KEY` and, under `'rentflow-auth'` in **sessionStorage**, `{state: {accessToken, refreshToken: null, user: null, organization: null}, version: 0}`, then `window.location.assign('/dashboard')`.
- `auth-store` persists with `createJSONStorage(() => (getViewAs() ? sessionStorage : localStorage))`. The full reload re-evaluates this and also empties the query cache.
- `endViewAs` removes both keys and `window.location.replace('/internal/users')`.
- `auth-store.logout()` calls `endViewAs()` and returns when viewing. That one place covers logout buttons, inactivity and failed refresh. In the 401 interceptor, call `logout()` for a view **before** the `/auth/` early return.

- [ ] **Step 1: Write the failing tests** (reset modules between cases; stub `window.location`)

```ts
const staff = JSON.stringify({ state: { accessToken: 'staff-a', refreshToken: 'staff-r' }, version: 0 })
localStorage.setItem('rentflow-auth', staff)
startViewAs(response)
expect(localStorage.getItem('rentflow-auth')).toBe(staff)
expect(JSON.parse(sessionStorage.getItem('rentflow-auth')!).state.refreshToken).toBeNull()
// with the view loaded:
useAuthStore.getState().logout()
expect(getViewAs()).toBeNull()
expect(localStorage.getItem('rentflow-auth')).toBe(staff)
// api-client: a 401 from '/auth/me' or '/properties' while viewing ends the view
//             and never requests '/auth/refresh'
// offline-queue: enqueue one item, then view: flush() returns {synced: 0, failed: 0, conflicts: []},
//             no request is made, the item is still 'pending'
// submitOrQueue while viewing: calls run(), enqueues nothing, even when navigator.onLine is false
```

- [ ] **Step 2:** `npx vitest run src/lib` fails.
- [ ] **Step 3:** Implement. `UsersTab`: replace the raw-token dialog with a dialog asking for a reason (5 to 300 characters), titled "View as <name>", button "View as customer"; hide the button for staff and disabled users. Banner at the top of both shells: "Viewing <name> at <organisation>. Read only." with an "Exit" button. While viewing, the shells do not render `OnboardingWizard`, `NpsPopup`, `MilestoneCelebration` or `InstallPrompt`.
- [ ] **Step 4:** `npx vitest run && npx tsc -b --noEmit && npx oxlint && npm run build` pass.
- [ ] **Step 5:** Confirm `src/sw.ts` still serves `/api/` with `NetworkOnly` and caches no API response, so nothing crosses identities. Record that in the handback.
- [ ] **Step 6: Commit** `feat: view a customer's account read-only from the admin area`

---

### Task 7: Require a passkey for staff (server)

**Files:**
- Create: `backend/app/services/staff_access_service.py`, `backend/alembic/versions/a1c3e5f7b9d2_session_passkey_verified.py` (`down_revision = "e5b8c1d4a7f3"`; re-check `alembic heads` first)
- Modify: `models/session.py` (`UserSession.passkey_verified_at: datetime | None`), `api/deps.py`, `services/auth_service.py`, `services/webauthn_service.py`, `api/v1/endpoints/auth.py`, `schemas/auth.py`, `schemas/user.py`, `scripts/create_superadmin.py`
- Test: `backend/tests/test_staff_passkey.py`; move `make_platform_staff` into `tests/conftest.py` and use it everywhere a test sets `is_platform_staff` (`test_customer_success.py`, `test_sprint26.py`, `test_document_vault_storage_limit.py`). It also stamps `passkey_verified_at` on the actor's sessions and adds a placeholder `WebauthnCredential`.

**Interfaces:**
- Produces:

```python
AdminAccess = Literal["ready", "setup_passkey", "sign_in_again"]
async def admin_access(db, user: User, session_id: uuid.UUID | None) -> AdminAccess | None  # None for non-staff
async def requires_passkey(db, user: User) -> bool        # staff with at least one credential
async def reset_passkeys(db, user: User) -> int           # delete credentials, revoke sessions, no commit
# UserProfile.admin_access: AdminAccess | None   (set by me, update_me and save_my_signature)
# LoginChallengeResponse.delivery may be "passkey"
# GoogleAuthResponse.status may be "passkey_required", with challenge_token and webauthn_options
```

- [ ] **Step 1: Write the failing tests**

```python
# admin gate (GET /api/v1/internal/users):
#   staff, no passkey                   -> 403 "Register a passkey to use the admin area"; me.admin_access == "setup_passkey"
#   register first passkey              -> same session now 200; me.admin_access == "ready"
#   session without passkey_verified_at -> 403 "Sign in with your passkey to use the admin area"; "sign_in_again"
#   verified session then revoked       -> 403 immediately, same access token
# sign-in for staff with a passkey:
#   password, with trusted device / manual delivery / REQUIRE_OTP=False -> otp_required, delivery "passkey", tokens None
#   /login/verify-otp with a valid code -> 401, no tokens
#   /login/resend-otp                   -> sends nothing
#   Google (patch verify_google_credential) -> status "passkey_required", tokens None
#   passkey assertion                   -> tokens, and the admin gate returns 200
#   assertion without the user-verified flag -> 401
#   after /auth/refresh                 -> still 200
# credentials for staff:
#   register or delete from an unverified session when one exists -> 403
#   delete the only passkey -> 409; with two, delete one -> 200
#   registration and removal write audit rows
# reset_passkeys: removes all, revokes sessions, returns the count
# customers: existing passkey and OTP tests unchanged
```

Give `SoftAuthenticator.create/get` a `user_verified: bool = True` argument that sets flag bit `0x04`.

- [ ] **Step 2:** `pytest tests/test_staff_passkey.py -q` fails.
- [ ] **Step 3:** Implement. `ready` means the token's `sid` is a session of this user, not revoked, not expired, with `passkey_verified_at` set; no `sid` is never `ready`. In `initiate_login` check `requires_passkey` before any bypass and generate no OTP. `_finalize_login(..., passkey_verified: bool = False)` stamps the session. For staff, use `UserVerificationRequirement.REQUIRED` and pass `require_user_verification=True` when verifying. `create_superadmin`: `SUPERADMIN_RESET_PASSKEYS=true` calls `reset_passkeys`; document it in the docstring.
- [ ] **Step 4:** `pytest -q` (whole suite) passes, including `test_migrations.py`.
- [ ] **Step 5: Commit** `feat: require a passkey for platform staff`

---

### Task 8: Require a passkey for staff (screens)

**Files:**
- Create: `frontend/src/features/internal/PasskeySetupPage.tsx`
- Modify: `features/auth/LoginPage.tsx`, `features/auth/GoogleSignIn.tsx`, `features/auth/RegisterPage.tsx`, `api/auth.ts`, `store/auth-store.ts` (`admin_access`), `components/ProtectedRoute.tsx`, `features/settings/SettingsPage.tsx` (export `PasskeysCard`, show a failed removal), `App.tsx`
- Test: `components/ProtectedRoute.test.tsx`, `features/auth/LoginPage.test.tsx`, `features/internal/PasskeySetupPage.test.tsx`

**Interfaces:**
- Consumes: Task 7's fields.
- Produces: `GoogleSignIn` prop `onPasskeyRequired(challenge: { token: string; webauthnOptions: string }): void` (`RegisterPage` sends the person to `/login`).

- [ ] **Step 1: Write the failing tests**

```tsx
// ProtectedRoute: admin_access 'setup_passkey' at /internal/users -> setup page; 'sign_in_again' -> logged out, "Sign in"
// LoginPage with delivery 'passkey': button "Use your passkey", no code field, no resend link
// LoginPage with no PublicKeyCredential: "This browser cannot use passkeys. Open RentFlow on its main address in an up-to-date browser."
// PasskeySetupPage: heading "Register a passkey", "Log out" button, no sidebar;
//   same unsupported message when PublicKeyCredential is missing;
//   a failed registration shows the server's message
```

- [ ] **Step 2:** `npx vitest run` fails on the new cases.
- [ ] **Step 3:** Implement. The setup page lives at `/internal/passkey-setup`, outside `AdminShell`, tells the person to register on two devices, and after success refetches `queryKeys.me` and goes to `/internal`.
- [ ] **Step 4:** `npx vitest run && npx tsc -b --noEmit && npx oxlint && npm run build` pass.
- [ ] **Step 5: Commit** `feat: passkey sign-in and setup screens for staff`

---

### Task 9: Verify and hand over

- [ ] **Step 1:** Run the `gates` skill (with R2 blanked for `pytest`). Report each line. Run `npx playwright test`; list failures that existed before this work separately.
- [ ] **Step 2:** Run the app locally. Create a local staff account with `scripts/create_superadmin.py`. In Playwright, add a CDP virtual authenticator (`WebAuthn.enable`, then `WebAuthn.addVirtualAuthenticator` with `hasUserVerification: true`, `isUserVerified: true`). Walk: sign in, register a passkey, open every admin screen, view as a customer, try a write, exit.
- [ ] **Step 3:** Screenshots of every admin screen at 1280px and 375px for Kelvin; nothing scrolls sideways at 375px.
- [ ] **Step 4:** Tell Kelvin before any push: register the passkey on two devices right after deploying; confirm the live API has `WEBAUTHN_RP_ID` and `WEBAUTHN_ORIGIN` matching `rent.kastra.co.ke` (see `render.yaml`), because a mismatch locks staff out of the admin area; admin sign-in will not work on the `vercel.app` address.
- [ ] **Step 5:** After deployment, set the spec's status line to built, then commit the spec and this plan.
