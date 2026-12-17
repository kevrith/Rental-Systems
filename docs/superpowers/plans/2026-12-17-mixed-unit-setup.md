# Mixed Unit Setup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let an owner or agent create all units of a property in one screen, each with its own name, type, rent and deposit, whether names are grouped by type or run in one mixed sequence.

**Architecture:** A new endpoint `POST /units/bulk-mixed` takes a property and a list of fully specified units and creates them all-or-nothing, sharing its insert loop with the existing `bulk_create_units`. A new frontend page generates names (prefix plus number, or letters), shows them as editable rows, supports fill-by-range and apply-to-selected, and validates live before saving. Name generation lives in a small pure module so it can be unit tested.

**Tech Stack:** FastAPI, SQLAlchemy async, Pydantic v2, pytest (backend); React with plain component state, TanStack Query, lucide-react, vitest (frontend).

**Spec:** `docs/superpowers/specs/2026-12-17-mixed-unit-setup-design.md`

## Global Constraints

- Unit names are unique per property (`uq_unit_number_per_property`); the check is case-sensitive, as in `_assert_unit_number_free`.
- At most 500 units per request, the same ceiling as `UnitBulkCreate.count`.
- No emojis anywhere; icons come from `lucide-react`.
- No secrets, passwords or tokens in any file.
- Do not touch the single-unit form, `BulkUnitsPage`, or the Excel import.
- The shared working tree has other sessions' uncommitted edits. Never run checkout, restore, stash or reset. Stage explicit paths only. Run `pre-commit run --files <paths>` and then `git commit --no-verify -m ... -- <paths>`, because the pre-commit hook stashes unstaged files. Do not push; pushing to `main` auto-deploys.
- Commit messages carry no `Co-Authored-By` line.

## Review Focus

- A name that clashes with an archived unit: the database constraint still applies, so the server must refuse it and the screen must show the server message, not crash.
- Names with leading or trailing spaces (" A01 "): trimmed on the server, and the screen must also compare trimmed names so " A01" and "A01" are flagged as a repeat.
- Letter generation past Z: the 27th name is `AA`, the 53rd is `BA`, not `A0` or `[`.
- Generating names twice with the same pattern: the second batch repeats names already in the table and must be flagged, not silently merged or dropped.
- A range whose start comes after its end, or names that are not in the table: selects nothing and says so, rather than selecting every row.
- Rent left blank or negative on a row: blocks saving, with the row marked.

---

### Task 1: Backend endpoint for mixed units

**Files:**
- Modify: `backend/app/schemas/property.py` (add `UnitMixedItem`, `UnitMixedCreate`)
- Modify: `backend/app/services/property_service.py` (extract `_insert_units`, add `bulk_create_mixed_units`)
- Modify: `backend/app/api/v1/endpoints/properties.py` (add route on `units_router`)
- Test: `backend/tests/test_mixed_unit_setup.py`

**Interfaces:**
- Produces schema `UnitMixedItem(UnitBase)` with `unit_number` stripped of surrounding spaces and still `min_length=1`.
- Produces schema `UnitMixedCreate(BaseModel)`: `property_id: uuid.UUID`, `units: list[UnitMixedItem]` with `min_length=1, max_length=500`. A model validator rejects repeated `unit_number` values with a 422 whose message starts `Repeated unit names:` and lists up to five.
- Produces `async def bulk_create_mixed_units(db, context, payload: UnitMixedCreate, request: Request | None = None) -> list[Unit]` in `property_service.py`, returning units in payload order.
- Produces `POST /api/v1/units/bulk-mixed`, status 201, response model `BulkCreateResult`, permission `require_write(Permission.UNIT_MANAGE)`.
- Produces private helper `async def _insert_units(db, context, property_id: uuid.UUID, rows: list[dict], request, summary: str) -> list[Unit]` used by both bulk functions: generates one reference per row with `reference_service.generate_reference(db, Unit, context.organization_id, "UNT")`, adds the `Unit` rows, flushes, records one audit entry with action `unit.bulk_created`, commits, refreshes and returns them.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_mixed_unit_setup.py`. Import `make_property` and `make_unit` from `tests.test_portfolio`. Each test posts to `/api/v1/units/bulk-mixed`.
  - `test_mixed_types_keep_their_own_rent_in_order`: three units `A01` Bedsitter 8000/8000, `A02` 1 bedroom 14000/14000, `A03` Bedsitter 8000/8000. Assert 201, `created == 3`, numbers `["A01","A02","A03"]` in order, `unit_type` and `monthly_rent` per row as sent (`"14000.00"`), all `status == "vacant"`, three distinct `reference_code` values starting `UNT-`.
  - `test_a_clash_with_an_existing_unit_creates_nothing`: existing unit `A02`; post `A01`, `A02`, `A03`. Assert 409, `"A02"` in detail, and `GET /api/v1/properties/{id}/units` still has exactly the one existing unit.
  - `test_a_clash_with_an_archived_unit_is_refused`: create `A01`, archive it with `DELETE /api/v1/units/{id}`, post `A01`. Assert 409 and `"A01"` in detail.
  - `test_repeated_names_in_one_request_are_refused`: `A01` twice. Assert 422, `"Repeated unit names"` in the response text, and no units created.
  - `test_names_are_trimmed_and_blank_names_refused`: `" A01 "` is stored as `"A01"`; a name of `"   "` returns 422; `" A01"` together with `"A01"` is a repeat and returns 422.
  - `test_empty_and_oversized_lists_are_refused`: `units: []` returns 422; 501 units return 422.
  - `test_another_organisations_property_is_not_reachable`: using `owner` and `other_owner`, `other_owner` posting to the owner's property gets 403 or 404 (match what `test_units_from_another_organization_are_not_reachable` expects for units and assert the same code the existing `get_property` raises).

- [ ] **Step 2: Run to verify they fail**

Run: `cd backend && pytest tests/test_mixed_unit_setup.py -v`
Expected: every test FAILS with 404 or 405 from the missing route.

- [ ] **Step 3: Implement the schemas** in `schemas/property.py` as described in Interfaces. `UnitMixedItem` adds a `field_validator("unit_number", mode="before")` that strips strings; `min_length=1` from `UnitBase` then rejects blanks. The `UnitMixedCreate` model validator collects repeated names after stripping.

- [ ] **Step 4: Refactor and implement the service** in `property_service.py`. Move the loop from `bulk_create_units` into `_insert_units` and have `bulk_create_units` call it with its existing summary text, so the existing bulk tests prove the refactor is safe. `bulk_create_mixed_units` calls `get_property`, queries existing names for the property with `Unit.unit_number.in_(names)` (archived units included, as in the current bulk check), raises the same 409 shape as `bulk_create_units` (`"These unit numbers already exist: ..."`), then calls `_insert_units` with one row dict per item (`item.model_dump()` including `unit_number`) and summary `f"Set up {n} units ({first}–{last})"`.

- [ ] **Step 5: Add the route** in `properties.py` directly after `bulk_create_units`, same dependencies and response shape.

- [ ] **Step 6: Run the new tests and the existing portfolio tests**

Run: `cd backend && pytest tests/test_mixed_unit_setup.py tests/test_portfolio.py -v`
Expected: all PASS, including `test_bulk_creation_*`. Per the project notes, blank the `R2_*` settings first so tests do not write to live storage, and check `DATABASE_URL` does not point at the live database.

- [ ] **Step 7: Run backend gates** with the `gates` skill (ruff, mypy, pytest for the touched files at minimum). Expected: ruff and mypy clean.

- [ ] **Step 8: Commit**

```bash
pre-commit run --files backend/app/schemas/property.py backend/app/services/property_service.py backend/app/api/v1/endpoints/properties.py backend/tests/test_mixed_unit_setup.py
git add -- backend/app/schemas/property.py backend/app/services/property_service.py backend/app/api/v1/endpoints/properties.py backend/tests/test_mixed_unit_setup.py
git commit --no-verify -m "feat: create units of mixed types in one request" -- backend/app/schemas/property.py backend/app/services/property_service.py backend/app/api/v1/endpoints/properties.py backend/tests/test_mixed_unit_setup.py
```

---

### Task 2: Name generation and row rules (pure module)

**Files:**
- Create: `frontend/src/features/units/unit-setup.ts`
- Test: `frontend/src/features/units/unit-setup.test.ts`

**Interfaces:**
- Produces `export const UNIT_TYPES: string[]`, the same list now local to `UnitFormPage.tsx` (Bedsitter, Single room, Studio, 1 bedroom, 2 bedroom, 3 bedroom, 4 bedroom, Maisonette, Bungalow, Shop, Office, Godown, Stall).
- Produces `export function letterName(index: number): string` with `index` starting at 0: 0 gives `A`, 25 gives `Z`, 26 gives `AA`, 27 gives `AB`, 51 gives `AZ`, 52 gives `BA`.
- Produces `export type NamePattern = { kind: 'number'; prefix: string; start: number; padding: number; count: number } | { kind: 'letters'; prefix: string; start: string; count: number }`. For `letters`, `start` is a letter name such as `A` and the generated names are `prefix + letterName(...)` from there.
- Produces `export function generateNames(pattern: NamePattern): string[]`.
- Produces `export type SetupRow = { key: string; unit_number: string; unit_type: string; bedrooms: string; bathrooms: string; monthly_rent: string; deposit_amount: string }`.
- Produces `export function selectRange(rows: SetupRow[], from: string, to: string): string[]`, returning the `key` of every row from the first row named `from` to the first row named `to` inclusive, in table order; empty when either name is not found or `from` comes after `to`. Names are compared trimmed.
- Produces `export function rowProblems(rows: SetupRow[], existing: string[]): Map<string, string>`, mapping a row `key` to one message, checked in this order: `"Needs a name"`, `"Repeated in this list"` (trimmed comparison; every row of a repeated name is flagged), `"Already used on this property"` (trimmed name in `existing`), `"Needs a rent"` (blank, not a number, or negative).

- [ ] **Step 1: Write the failing tests** in `unit-setup.test.ts`:
  - `letterName`: indexes 0, 25, 26, 51, 52, 701 (`ZZ`), 702 (`AAA`).
  - `generateNames` number pattern: prefix `A`, start 1, padding 2, count 3 gives `["A01","A02","A03"]`; empty prefix, padding 0, start 1, count 4 gives `["1","2","3","4"]`; padding 2 across 99 to 101 gives `["99","100","101"]` (no truncation).
  - `generateNames` letters pattern: start `Y`, count 4 gives `["Y","Z","AA","AB"]`; prefix `Block ` with start `A`, count 2 gives `["Block A","Block B"]`.
  - `selectRange`: `A01` to `A03` over `A01..A05` selects three keys in order; `A03` to `A01` returns `[]`; unknown name returns `[]`; trimmed names match.
  - `rowProblems`: a blank name, two rows named `A01` and ` A01 ` (both flagged repeated), a name present in `existing`, and a rent of `""`, `"abc"` and `"-5"` each yield the exact messages above; a fully valid row is absent from the map; a rent of `"0"` is valid.

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx vitest run src/features/units/unit-setup.test.ts`
Expected: FAIL, module not found.

- [ ] **Step 3: Implement** the module to the signatures above. `letterName` is bijective base-26 (no zero digit). For the `letters` pattern, convert the start letters back to an index with the inverse of `letterName`, rejecting non-letters by returning an empty list.

- [ ] **Step 4: Run to verify they pass**

Run: `cd frontend && npx vitest run src/features/units/unit-setup.test.ts`
Expected: all PASS.

- [ ] **Step 5: Commit** (same hook-and-explicit-path pattern as Task 1, paths `frontend/src/features/units/unit-setup.ts` and its test), message `feat: name generation and row checks for unit setup`.

---

### Task 3: Set up units screen

**Files:**
- Create: `frontend/src/features/units/UnitSetupPage.tsx`
- Modify: `frontend/src/api/index.ts` (add `bulkCreateMixed` to `unitsApi`)
- Modify: `frontend/src/App.tsx` (lazy import and route `/units/setup`)
- Modify: `frontend/src/features/properties/PropertyDetailPage.tsx` (add a "Set up units" link beside "Add many")
- Test: `frontend/src/features/units/UnitSetupPage.test.tsx`

**Interfaces:**
- Consumes everything exported from `unit-setup.ts` in Task 2.
- Produces `unitsApi.bulkCreateMixed: (body: unknown) => post<{ created: number; units: Unit[] }>('/units/bulk-mixed', body)`.
- Produces `export function UnitSetupPage()` at route `/units/setup?property_id=<uuid>`.

- [ ] **Step 1: Write the failing test** in `UnitSetupPage.test.tsx`, rendering the page in a router and query provider with `propertiesApi.list`, `propertiesApi`'s unit list call and `unitsApi.bulkCreateMixed` mocked (follow how `OrganizationsTab.test.tsx` mocks the API). Tests:
  - `generating names adds one row each`: choose a property, set prefix `A`, start 1, padding 2, count 3, press "Add names"; three rows `A01`..`A03` appear.
  - `fill by range sets type and rent on those rows only`: with rows `A01`..`A04`, range `A01` to `A02`, type `Bedsitter`, rent `8000`, press "Apply"; rows 1 and 2 show those values and rows 3 and 4 stay blank.
  - `save is disabled while a row has a problem and enabled when all are valid`.
  - `saving sends one request with every row in order`: `bulkCreateMixed` is called once with `property_id` and `units` of the right length, `unit_number` trimmed, `monthly_rent` and `deposit_amount` as strings, blank `unit_type` as `null`, blank bedrooms and bathrooms as `null`; then the page navigates to `/properties/<id>`.
  - `a server clash shows its message and keeps the rows`.

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx vitest run src/features/units/UnitSetupPage.test.tsx`
Expected: FAIL, module not found.

- [ ] **Step 3: Implement the page.** Plain `useState` (not react-hook-form) for rows and generator inputs; reuse `PageHeader`, `Card`, `Field`, `Input`, `Select`, `Button`, `Alert` and the `UNIT_TYPES` list. Import `UNIT_TYPES` from `unit-setup.ts`, and replace the local copy in `UnitFormPage.tsx` with that import so both pages share one list. Layout, top to bottom:
  1. Property select (preselected from `property_id`), which also loads the property's existing unit names for `rowProblems`.
  2. "Add names" card: pattern toggle (Prefix and number / Letters), the fields for that pattern, a preview of up to four names with `…`, and an "Add names" button that appends rows after the existing ones.
  3. "Apply to rows" card: range from and to, type (with the type list plus a free-text option), bedrooms, bathrooms, rent, deposit, and an "Apply" button that fills only the fields that were filled in, on the rows from `selectRange` plus any ticked rows. Show "No rows match that range" when the range selects nothing.
  4. Rows table: tick box, name, type, bedrooms, bathrooms, rent, deposit and a remove button per row (lucide `Trash2` icon). A row with a problem shows its message beneath the name in danger text.
  5. Summary line (unit count and total monthly rent), `ExtraUnitsNotice` with `adding` set to the row count, any server error in an `Alert`, and Cancel and "Create N units" buttons. "Create" is disabled when there are no rows or any row has a problem.
  On success, invalidate `['units']`, `['properties']`, `['dashboard']`, mark the `added_units` onboarding step exactly as `BulkUnitsPage` does, and navigate to `/properties/<id>` with the message `N units created`.

- [ ] **Step 4: Wire the route and links.** Add the lazy import and `<Route path="/units/setup" element={<UnitSetupPage />} />` next to the `/units/bulk` route in `App.tsx`. Add a `linkButtonClass('outline', 'sm')` link "Set up units" with a lucide `ListPlus` icon to `/units/setup?property_id=${propertyId}` in the `PropertyDetailPage.tsx` header group, and a matching `Link to="/units/setup"` in `UnitsPage.tsx` next to its "Add many" link. `frontend/src/api/index.ts` already carries another session's uncommitted edit, so stage only your own line for the commit: write a patch of just your hunk and apply it with `git apply --cached`, then confirm `git diff --cached -- frontend/src/api/index.ts` shows only `bulkCreateMixed`.

- [ ] **Step 5: Run to verify tests pass**

Run: `cd frontend && npx vitest run src/features/units src/test/ui-standard.test.ts`
Expected: all PASS.

- [ ] **Step 6: Run frontend gates** with the `gates` skill (tsc, oxlint, build). Expected: all clean.

- [ ] **Step 7: Check it in the browser.** Run Playwright against `vite preview` (the `dev-dist` folder is root-owned, so `npm run dev` crashes). Sign in as the demo owner, open a property, generate `A01`..`A06` as letters-and-numbers, fill `A01`..`A03` as Bedsitter at 8000 and `A04`..`A06` as 1 bedroom at 14000, save, and confirm the six units appear on the property with the right rents. Repeat with the letters pattern. Take a screenshot at a phone width (390 px) to confirm the table scrolls horizontally rather than breaking the layout. Use only a local or test database; check `DATABASE_URL` first.

- [ ] **Step 8: Commit** the five files with explicit paths and the hook pattern from Task 1, message `feat: set up units of mixed types in one screen`.
