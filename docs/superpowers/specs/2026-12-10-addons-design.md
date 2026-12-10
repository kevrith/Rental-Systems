# Add-ons: switched on by staff, billed at renewal

Status: approved by Kelvin on 10 Dec 2026 and built the same day (not yet committed).

## Why

The pricing page lists add-ons (eTIMS, analytics, vacancy portal, open API, extra
storage). Today they are only text. Nothing records that a customer has one,
nothing charges for it, and staff have no screen to switch one on. Kelvin wants
to be able to say "contact us" and then actually do it, with the customer told
the amount before they are charged. (He chose option B: record and bill, no
feature locking.)

## Goals

1. Staff can switch an add-on on or off for an organisation from the staff
   organisation drawer.
2. An active add-on is added to that organisation's renewal total, and shown to
   the customer in the renewal notice before the charge.
3. Extra storage really adds 50GB to the organisation's storage limit.
4. The customer can see which add-ons they have and what they cost.
5. Every switch is written to the audit log.

## Non-goals

- Customers switching add-ons on or off themselves.
- Locking any feature behind an add-on. eTIMS, analytics, vacancy portal and API
  keep working for everyone, as they do now. The add-on is only recorded and billed.
- The SMS bundle. No SMS allowance is counted anywhere, so there is nothing to add to.
- Pro-rating, quantities (two lots of 50GB), discounts, or a separate invoice per add-on.
- Adding add-ons into the first checkout total (see "Known limits").
- Changing the amount staff type for a direct payment (see "Known limits").

## Anti-goals

- Charging an add-on amount the customer was not told.
- Charging a gifted account.
- Deleting or hiding any customer data when a storage add-on ends.
- Raising an existing customer's add-on price because the price list changed.

## Constraints

- Prices on the pricing page (`frontend/src/features/marketing/plans.ts`) and
  the amounts charged must agree. Same rule as the plan prices in
  `backend/app/core/plans.py`.
- Renewal charges already follow "never more than the customer was told"
  (`_renewal_amount` in `subscription_service.py`). Add-ons must follow the same rule.
- The stored subscription amount stays the plain plan price. Several places
  compare it to the plan price.
- Staff actions use `require_platform_staff` and write an audit entry, like gifts.

## Approaches considered

| Option | Trade-off | Outcome |
|---|---|---|
| 1. Add-ons table, added into the renewal total | Reuses the renewal-notice safety rule. Plan price untouched. | **Chosen by Kelvin** |
| 2. Fold the price into the subscription amount | Simplest charge, but goes stale on plan change or annual switch. | Not chosen |
| 3. A separate invoice per add-on | Most flexible, but a lot of new billing for six small items. | Not chosen |

## Design

### Add-on catalogue (in code, `backend/app/core/plans.py`)

| Key | Name | Monthly (KES) | Already included on |
|---|---|---|---|
| etims | eTIMS compliance module | 300 | Professional, Business |
| analytics | Advanced analytics | 800 | none |
| vacancy_portal | Vacancy marketing portal | 300 | none |
| open_api | Open API access | 1,000 | Business |
| extra_storage | Extra document storage (50GB) | 200 | none |

Switching on an add-on the plan already includes is refused with a plain message
("Already included in this customer's plan"). Annual customers pay ten months'
price for twelve months' service, like the plan.

### Storage of what each customer has

A new table `organization_addons`: id, organization, add-on key (a string
checked against the catalogue in code, so adding an add-on later needs no
migration), the monthly price when it was switched on (a snapshot), start date,
end date (empty while active), who switched it on, created time. At most one
active row per organisation and add-on. Row-level security like the other
per-organisation tables.

### Staff screen

A new "Add-ons" tab in the organisation drawer
(`frontend/src/features/internal/tabs/OrgDetailDrawer.tsx`):

```
Add-ons                                   Monthly add-ons: KES 1,100
-----------------------------------------------------------------
eTIMS compliance module        KES 300    Included in Professional
Advanced analytics             KES 800    [ Switch on ]
Vacancy marketing portal       KES 300    On since 10 Dec 2026   [ Switch off ]
Open API access                KES 1,000  [ Switch on ]
Extra document storage (50GB)  KES 200    On since 10 Dec 2026   [ Switch off ]
```

Notes under the list: "Billed from the next renewal. The customer is told the
new amount first." and "Features are not locked; this records and bills only."
Backend: `GET /internal/organizations/{id}/addons`,
`POST /internal/organizations/{id}/addons/{key}/start`,
`POST /internal/organizations/{id}/addons/{key}/end`.

### Billing

- The renewal-notice task (`tasks/scheduled.py`) sends the amount
  `subscription.amount + extra unit cost + active add-ons`, and the message names
  the add-on part ("including KES 1,100 for add-ons"). That sum is stored as the
  noticed amount.
- `_renewal_amount` follows the same rule as extra units: charge no more than
  the noticed amount; add-ons switched on since the notice wait for the next
  notice; add-ons switched off since lower the charge.
- Gifted accounts are skipped, as they already are.
- Starting an add-on takes effect from the next renewal notice. Ending one stops
  it from the next notice too.

### Extra storage

`effective_storage_limit_bytes` adds 50GB for each active extra-storage add-on,
on top of the plan limit or a staff-set override. It applies immediately.
When the add-on ends, the limit drops back; anything already stored stays, and
only new uploads are blocked while usage is over the limit.

### Customer view

The billing settings page shows a read-only "Add-ons" list (name, monthly price,
since when) and the total that will be charged at renewal. Customers are told to
contact RentFlow to change them.

### Pricing page

`plans.ts` add-on prices already updated to 300 / 800 / 300 / 1,000 / 200. The
SMS bundle is removed from the list (my call, see below). The "contact us" wording
stays.

## Known limits (stated, not hidden)

- The first checkout total (plan + extra units) does not include add-ons. They
  start appearing at the next renewal notice.
- Customers who pay by hand (no saved card) are not charged automatically. The
  drawer shows the monthly add-on total so staff can include it when they record
  a payment. The record-payment dialog's default amount is unchanged.
- Add-ons can be switched on for an account that has no subscription yet; they
  are recorded and billed once a card subscription renews.
- Prices on the page and in code are kept in step by hand.

## Calls I made (Kelvin to check)

1. SMS bundle left out of the switchable list and removed from the pricing page.
2. On or off only, no quantities.
3. No required reason when switching an add-on, but the audit entry records who and when.
4. Existing add-ons keep the price they were switched on at.
5. Billed from the next renewal notice, never mid-period.
6. Direct payers: show the add-on total, do not change the dialog default.

## Left to the builder

- How `effective_storage_limit_bytes` learns about add-ons (it has no database
  session today). Keep one place that computes the limit.
- Exact wording of the renewal notice and customer-facing text.
- Migration details and the RLS policy, following the existing tables.
- Tests: catalogue and quoting, start/end rules (included plans, duplicates),
  renewal notice and charge cap with add-ons, gift skip, storage limit, staff
  endpoints (platform staff only), drawer tab, billing page list. Update any
  existing test that hard-codes notice amounts.
