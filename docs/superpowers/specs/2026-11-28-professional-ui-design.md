# Professional interface for every user type

Status: approved by Kelvin on 2026-11-29. Apart from making light the default
theme, nothing here is built.

## Why

The app should look like an enterprise product for every user: tenant,
caretaker, owner, agency, team, owner-portal user and platform admin. On a phone
in dark mode the tenant portal showed white pages, dark cards and invisible
values.

## What is wrong today

- 107 of 130 screen and component files have no dark styles, while the shared
  cards do. Light is now the default, but the theme button can still produce the
  broken mix.
- Each role has the same flat cards and little hierarchy. The tenant's balance,
  home details and invoices all carry the same weight.
- The tenant portal header shows a person's name and no product or organisation
  identity.
- A balance past its due date still reads "Due", not "Overdue".
- Light grey text (`slate-400`) is common and is hard to read on white
  (about 2.6:1).
- The staff sidebar is one long list of about 30 links.
- Caretakers use the same drawer menu as office staff, although they work one
  handed on a phone.

## Goals

1. One visual standard, matching the landing page, on every screen.
2. Each user type sees their most important information first.
3. Readable on a 375px phone, outdoors, with 44px touch targets.
4. Text meets WCAG AA contrast (4.5:1 for normal text).

## Non-goals

- New features, or changes to the API, permissions or data.
- A new component library, icon set or charting library.
- A dark theme.
- Agency white-labelling.
- Finding out why past-due invoices still say "Pending". That is a separate bug
  to investigate.

It has failed if screens change colour but look as plain as before, if different
screens follow different rules, or if a task takes more taps than today.

## Approaches considered

| Option | Trade-off | Outcome |
|---|---|---|
| A. Polish colours and spacing | Quick; layouts stay as plain as now | Not chosen |
| B. Shared design first, then each user type | Consistent; takes several rounds | Chosen |
| C. Design every screen separately | Most tailored; very slow, and screens can drift apart | Not chosen |

## The standard

### Colour

Taken from the landing page. These are the tokens already in `index.css`.

| Use | Token | Hex | Contrast with white |
|---|---|---|---|
| Buttons, links, active items | `brand-600` | #0065D2 | 5.6:1 |
| Hover, headline panels | `brand-700` | #004EAD | 7.8:1 |
| Tinted highlight | `brand-50` | #ECF6FF | background only |
| Paid, healthy | `money-700` | #006C35 | 6.6:1 |
| Pending, warning | `warn-700` | #A75000 | 5.5:1 |
| Overdue, error | `danger-700` | #A50D1C | 7.8:1 |

Pages are `slate-50`, cards white with a `slate-200` border. Text is `slate-900`,
secondary text `slate-600` or `slate-500`, never `slate-400`. Components use
tokens only; chart colours written as hex move into tokens.

### Light only

The theme button is removed everywhere, including the landing page, and a
previously saved dark choice is ignored. This is the builder's proposal.

### Shared pieces

- **Header:** logo, organisation name and page actions in the same places.
- **Page title:** title, one line of context, one primary action.
- **Headline panel:** the one number or task that matters most, on `brand-700`
  with white text. At most one per screen.
- **Stat cards:** label, large figure with aligned digits, short comparison.
- **Lists and tables:** tables on desktop; on a phone, stacked rows with the
  amount and status on the right instead of sideways scrolling.
- **Status badges:** the same word and colour for a status on every screen, with
  text as well as colour.
- **Forms:** one column on phones, grouped under headings, errors beside the
  field.
- **Empty, loading and error states:** say what happened and what to do next.

## By user type

| User | Layout | First thing on screen |
|---|---|---|
| Tenant | Header with organisation, bottom tabs | Balance, due or overdue, how to pay |
| Caretaker | Bottom tabs on phones: Today, Payments, Meters, Requests, More | Today's tasks and the three quick actions |
| Owner and team | Sidebar with collapsible groups | Collection, arrears, occupancy, items needing action |
| Agency | Same sidebar | Portfolio figures and approvals waiting |
| Owner-portal user | Simple header, no operations menu | Collected, paid out, occupancy, arrears |
| Platform admin | Layout from the staff admin plan | Platform overview |
| Signed-out visitor | Sign-in and public forms in one frame | The one thing the page asks for |

Menu items stay governed by the same permission checks as today.

Tenant home:

```
[logo] Organisation name                 [settings] [log out]
Hello, George
+------------------------------------------------------+
| Balance due                               [Overdue]  |  headline panel
| KES 12,000.00                                        |
| Oldest due 10 Oct 2026                  [How to pay] |
+------------------------------------------------------+
 Your home        Property, unit, rent, lease end
 Invoices         Month and reference    amount, status
 [Documents]      [Give notice]
 [Home] [Payments] [Documents] [Requests] [Signature]
```

Staff overview on desktop:

```
+------------+------------------------------------------------+
| RentFlow   | Organisation            [search] [help] [bell] |
|            |------------------------------------------------|
| Overview   | Welcome back                   [Record payment]|
| Portfolio  | [Expected] [Collected] [Arrears] [Occupancy]   |
| Tenancy    | [Needs your action                           ] |
| Money      | [Income, last 6 months       ] [Unit mix     ] |
| Operations |                                                |
+------------+------------------------------------------------+
```

## Order of work

1. Foundation: colour rules, shared pieces, light only.
2. Tenant portal.
3. Caretaker screens.
4. Owner, team, agency and owner-portal screens, in batches by menu group.
5. Sign-in and public pages.
6. Platform admin, together with
   `2026-11-28-staff-admin-area-design.md`.

Each round ends with phone and desktop screenshots for review before the next
one starts.

The staff admin plan has not been approved. It sketches a theme button in the
admin header, which this design removes, and it leaves admin screen content
unchanged, which round 6 would revisit. If it is not built, round 6 restyles the
current admin screens.

## Done when

- Every screen for every user type follows the standard.
- No screen scrolls sideways at 375px.
- Text and background pairs in use pass AA.
- Frontend tests, type check, lint, build and browser tests pass. Browser test
  failures that existed before are listed separately.
- Screenshots of each round have been reviewed.

## Left to the builder

Component structure, spacing and type sizes, which tables become stacked rows,
how sidebar groups remember being open, and whether unused dark classes are
removed as files are edited or in one pass.
