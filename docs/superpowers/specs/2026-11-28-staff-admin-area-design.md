# Staff admin area

Status: approved by Kelvin on 2026-11-30, passkey included. Built and deployed
on 2026-11-30.

## Where this fits

This is the first of five pieces of admin work. The order was agreed on
2026-11-30. Each later piece gets its own design before it is built.

1. Admin layout, "view as", audit and passkey (this document).
2. Money: gifts, payments made directly to RentFlow, revenue, trials ending,
   overdue subscriptions and plan unit limits. A gift is free access for either
   one year or forever, chosen when it is given.
3. Support: search by phone, email or M-PESA code, one history per customer,
   correcting a phone or email, and issuing a sign-in code.
4. A first screen answering "what needs me today?", including failed M-PESA
   callbacks, messages and background tasks, and customers who have gone quiet
   or are stuck in setup.
5. Closing a customer account, with a data export first.

Later pieces add sidebar entries, so the sidebar must take new sections easily.
Colours and shared pieces follow `2026-11-28-professional-ui-design.md`, which
is light only.

## Why

A platform staff account lands in the landlord app, with three admin links added
to the bottom of the sidebar. The admin should be an admin product of its own,
and it should be safe enough to hold cross-tenant access to every customer.

## What is wrong today

- Staff land on the landlord dashboard of an empty placeholder organisation.
- The admin page is nested inside the landlord layout, so it has two sidebars.
- The page says "all actions are audited". Only suspend, reactivate and
  impersonate write an audit entry.
- "Impersonate" shows a raw token and says to paste it into
  `localStorage['access_token']`. The app does not read that key, so the
  instructions cannot work.
- The `impersonated_by` claim in that token is never read.
- With `OTP_DELIVERY=manual`, a staff account signs in on password alone.
- Re-running a scheduled task goes through the landlord endpoint `/tasks`,
  limited to `system_admin`.

## Goals

1. Staff sign in and land in an admin-only layout with one sidebar.
2. Seeing a customer's view works from a button, is read-only and is obvious
   on screen.
3. Every change made from the admin area is in the audit log.
4. Admin access needs a passkey as well as a password.

## Non-goals

- Staff permission levels. Every staff account stays equal.
- Logging what staff read. Starting a "view as" session is logged; opening a
  list is not.
- New admin features, pagination, or redesigning the existing screens' content.
- A separate app or subdomain.
- Blocking the landlord API for staff accounts. Their organisation is an empty
  placeholder, so there is nothing there to reach.

## Approaches considered

### Layout

| Option | Trade-off | Outcome |
|---|---|---|
| Admin-only layout in the same app | One codebase and deployment; staff and customers share a front-end bundle and domain | Chosen |
| Separate app on its own subdomain | Stronger isolation; a second build and deployment to maintain | Not chosen |
| Hide the landlord menu from staff | Quickest; changes appearance only | Not chosen |

### Second factor

| Option | Trade-off | Outcome |
|---|---|---|
| Passkey (fingerprint, face or security key) | Registration and sign-in already exist; resists phishing; tied to one domain | Chosen |
| Authenticator app codes | Works on any domain; needs new secret storage, screens and a library | Not proposed |
| SMS codes | Already exists; needs paid SMS delivery, which is switched off | Not proposed |

## Design

### 1. Admin layout

A new `AdminShell` with one sidebar. Each section gets its own URL, replacing
the tab state in `SuperAdminDashboard`. The existing tab components are reused.

```
RentFlow - Platform administration                               [bell]
------------------+----------------------------------------------------
 Overview         |
 Organisations    |   (current section)
 Users            |
 Customer health  |
 Content          |
 Broadcast        |
 Breach register  |
 Audit log        |
 Task runner      |
                  |
 My account       |
 Log out          |
```

Routes: `/internal` for the overview, and under it `/internal/organizations`,
`/internal/users`, `/internal/health`, `/internal/content`,
`/internal/broadcast`, `/internal/breaches`, `/internal/audit`,
`/internal/tasks`, `/internal/account` and `/internal/notifications`.

- The two "Content" entries become one.
- "My account" reuses the profile, password, passkey and session settings.
- The shell keeps the inactivity logout and uses the existing components and
  colours.
- It does not load landlord-only pieces: onboarding wizard, satisfaction
  survey, milestone celebration, trial banner, command palette, changelog and
  help panel.
- `is_platform_staff` decides the routing. Staff are sent to `/internal` after
  sign-in, and landlord or tenant routes redirect them there unless a "view as"
  session is active. Customers still cannot open `/internal`.

A staff account can no longer use the landlord screens. Anyone who also manages
property needs a separate landlord account.

### 2. View as a customer

- The button replaces the raw-token dialog and asks for a short reason.
- The server issues a 30-minute token with no refresh token. It refuses
  disabled accounts and any staff account.
- **Read-only, enforced on the server.** A request carrying `impersonated_by`
  is refused unless it is `GET`, `HEAD` or `OPTIONS`. The server also checks
  that the staff member named is still active staff.
- Such a token never passes the admin gate.
- The customer's organisation gets an audit entry with the staff member and the
  reason.
- A banner stays on screen: who is being viewed, their organisation, "read
  only", and Exit.
- The view lives in that browser tab only. The saved staff session and profile
  are not overwritten.
- When the token expires or is rejected, the view ends and returns to the
  admin. It must never fall back to refreshing with the staff session, which
  would silently turn the next request into a staff request.
- Cached data is cleared on entering and leaving. Offline queueing is off while
  viewing. The service worker's caching must be checked so data cannot cross
  between identities.

Changes on a customer's behalf still go through the admin screens that already
do that (units, tenants, plan, suspension).

### 3. Audit

- Every admin endpoint that changes something writes one entry: actor, action,
  target, request details, and before and after values for edits.
- Changes to a customer go in that customer's log. Platform-wide changes
  (broadcast, help articles, changelog, breach records) go in the platform
  organisation's log.
- This covers user disable, password reset link, session revoke, plan change,
  organisation create, unit and tenant create, edit and archive, alert
  acknowledge, broadcast, content, breach actions and task re-runs.
- Secrets are never recorded: no reset links, temporary passwords or tokens.
- A test lists the admin router's changing endpoints and fails if one has no
  expected audit action, so a new endpoint cannot slip through.
- Task re-run moves to `/internal/tasks/{task_name}/run` and is removed from
  `/tasks`. Landlords keep their read-only task status.
- The banner wording becomes "Changes are audited".
- Staff cannot disable their own account.

### 4. Passkey for staff

- A staff account with a passkey must use it to finish every sign-in, by
  password or Google. Trusted devices, one-time codes, manual delivery and
  `REQUIRE_OTP=false` do not skip it. User verification is required.
- A staff account with no passkey can sign in but can only reach the passkey
  setup screen. The admin API refuses it.
- Sessions record whether a passkey was used (a new `passkey_verified_at`
  column, with a migration). The admin gate checks that the session is live and
  verified, so revoking a session takes effect immediately.
- Registering the first passkey verifies the current session. Adding or
  removing one afterwards needs a verified session, and the last one cannot be
  removed.
- Recovery after losing every passkey: `create_superadmin` with
  `SUPERADMIN_RESET_PASSKEYS=true` removes them and revokes sessions. This
  needs database access. Registering two passkeys avoids it.

Limits to know about:

- Until the first passkey is registered, someone with the password could
  register theirs. Register straight after deploying. Registration is audited.
- Passkeys are tied to `WEBAUTHN_RP_ID`, set to `rent.kastra.co.ke`. Staff will
  not be able to sign in through the backup `vercel.app` address.
- Changing that domain later means resetting and re-registering passkeys.

## Order of work

1. Audit entries and the task re-run move.
2. Server rules for "view as".
3. Admin layout and routing, with the "view as" button and banner.
4. Passkey requirement.

Each step is usable and testable on its own.

## Done when

- A staff account sees no landlord screen unless viewing as a customer.
- A "view as" session can browse and cannot change anything, checked by tests
  against the API.
- Every changing admin endpoint has an audit test.
- A password alone does not open any admin endpoint.
- The backend and frontend quality gates pass, existing tests are updated for
  the new staff requirements, and the admin screens work at phone width.

## Left to the builder

Component and file structure, exact wording, how the tab-scoped session is
held, and how passkeys are simulated in browser tests.
