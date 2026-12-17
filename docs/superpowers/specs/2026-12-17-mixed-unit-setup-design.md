# Mixed unit setup — design

Date: 2026-12-17. Status: awaiting approval.

## Intent and why

A property often has units of different types (bedsitter, 1 bedroom, 2 bedroom) at different rents and deposits. Clients name them in two ways:

- **Grouped:** each type has its own names (bedsitters A01–A06, one-bedrooms B01–B10).
- **Mixed:** one run of names for the whole building (A01–A20), with the types interleaved through it.

Units already store their own name, type, rent and deposit, so nothing is wrong with the data. The gap is setup. The "Add many units" screen (`BulkUnitsPage` in `frontend/src/features/units/UnitFormPage.tsx`) creates one batch with one type, one rent and one prefix-plus-number pattern. A mixed building means many batches or hand-typed units. Names are prefix plus an integer only, so letter-only names (A, B, … Z, AA) are not possible.

The goal is to let an owner or agent describe a whole building in one sitting, whichever naming style the client uses.

## Goals

- One screen to create all units of a property, each with its own name, type, rent and deposit.
- Names generated first, then types and prices set per row, so interleaved layouts work.
- Fill by range: "A01 to A06 are bedsitters at 8,000" sets those rows in one step.
- Name patterns: prefix plus number (with optional zero-padding), and letter sequences.
- Nothing is created unless every row is valid. All rows are created together or none are.

## Non-goals

- No change to the existing single-unit form, the existing single-batch bulk screen, or the Excel import.
- No stored "unit type" template that updates rents later. Type is still a free label on each unit.
- No editing of existing units in this screen. It only creates.

## Anti-goals

- No half-created buildings: a name clash must not leave some rows saved.
- No silent renames: a clashing name is shown and blocks saving, never auto-changed.

## Constraints

- Unit names must stay unique per property (`uq_unit_number_per_property`).
- The existing bulk endpoint creates at most 500 units. Keep the same ceiling.
- Follow the existing bulk-create behaviour: generate each unit's reference code with `reference_service`, record one audit entry, commit once.
- No emojis. Use lucide-react icons.
- Unit-count limits: the existing bulk endpoint enforces none. This one does the same, and the plan step should check whether any limit applies elsewhere.

## Approaches considered

1. **Blocks with "continue numbering".** Simple, but cannot express interleaved types such as A01 bedsitter, A02 two-bedroom, A03 bedsitter.
2. **Names first, then a table of rows (chosen).** Handles grouped, runs and interleaved layouts. More clicking for a neat building, offset by fill-by-range.
3. **Excel import only.** Already works, but leaves the typing in a spreadsheet, which is the pain.

Kelvin picked option 2 on 2026-12-17 because it covers every layout.

## Design

**Screen:** a new "Set up units" page for a chosen property, reached from the property detail page next to the existing "Add many units" link.

1. **Generate names.** Choose a pattern and a count:
   - Prefix plus number: prefix, start number, zero-padding, e.g. A01 onward.
   - Letters: A, B, … Z, AA, AB, …
   - Numbers only is prefix plus number with an empty prefix.
   A preview of the names shows before rows are made. Generating can be done more than once, so a building can combine patterns (A01–A06, then 1–4). New rows append after the existing ones.
2. **Edit rows.** A table with one row per unit: name, type (the existing type list plus free text), bedrooms, bathrooms, rent, deposit. Rows can be selected, and "apply to selected" sets type, rent and deposit on all of them. A range box ("from A01 to A06") selects rows by position. Individual cells can be edited, and rows can be removed.
3. **Check and save.** Live checks show per row: name empty, name repeated inside the table, name already used on that property, rent missing. Save is disabled while any row has a problem. The summary shows the count and total monthly rent potential.

**Backend:** `POST /units/bulk-mixed`, taking `property_id` and a list of units (the fields of `UnitBase`, up to 500). It checks for duplicate names inside the list and for names that already exist on the property, and returns a 409 listing the first few clashes, as the current endpoint does. On success it creates all units in one transaction and returns them. It lives beside `bulk_create_units` in `property_service.py` and reuses its reference-code and audit code.

**Naming helper:** the letter-sequence generator is a small pure function on the frontend, used for the preview and the rows. The server only sees the final names, so it needs no knowledge of patterns.

## Left to the builder

- Exact table layout and keyboard behaviour (tab between cells, paste of a column).
- Whether a paste of tab-separated rows from a spreadsheet is supported in the first version (nice to have, not required).
- Test coverage: backend tests for clash detection and all-or-nothing creation, a frontend test for the letter generator and range selection.
