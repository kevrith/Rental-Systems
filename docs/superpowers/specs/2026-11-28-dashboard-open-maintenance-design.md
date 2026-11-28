# Open maintenance on the home screen

Status: approved, with both additions and the SMS button. Nothing here is built.

## Why

A reported problem currently shows as a notification and on the Maintenance
page. Once the notification is read, a landlord can forget the job. The people
responsible (landlord, manager, caretaker, plumber) should see it as a priority
until the work is done.

## Goals

1. A report is visible on the home screen without opening Maintenance.
2. It stays there until the work is completed (or the request is rejected).
3. The most pressing job is first.
4. The caretaker and the assigned plumber hear about their jobs.

Non-goals: a plumber or vendor login, a new job status, changes to who may
approve or assign, and the tenant portal.

It has failed if an open emergency can be below the visible rows, or if a
caretaker sees a job at a property they are not assigned to.

## What happens today

- A new request notifies the owner, agency admin and property managers (in-app,
  push, WhatsApp). Caretakers are not notified.
- The landlord dashboard and agency page do not list or count requests.
- The caretaker home has an "Open maintenance" card, below meter readings.
  Emergencies are not sorted first.
- A vendor has no login. Assigning one sends WhatsApp and SMS.

## Approaches

| Option | Trade-off | Outcome |
|---|---|---|
| A. Filter the existing maintenance list in the browser | No API change; the list includes closed jobs and is capped, so the count can be wrong | Not chosen |
| B. A small "open maintenance" summary in the API | One new endpoint; correct counts and order, reused by every screen | Chosen (builder's call) |
| C. Add it to the financial dashboard response | Needs financial permission and does not serve the agency or caretaker screens | Not chosen |

The owner chose that a job stays on the card until completed, rather than only
until reviewed.

## Design

### The card

```
Maintenance: 3 open, 1 new                      View all
  Emergency  Burst pipe     Unit B4   Submitted     2h ago
  Routine    Leaking tap    Unit C2   In progress   Overdue
  Urgent     Broken lock    Unit A1   Assigned      3d ago
```

- Open means submitted, under review, approved, assigned or in progress.
- "New" means still submitted.
- Order: emergencies, then overdue, then urgent, then routine. Within a group,
  the longest waiting comes first.
- Five rows, with the total count. Each row opens the request.
- It refreshes every minute and after any change to a request.

| Screen | Placement | When nothing is open |
|---|---|---|
| Landlord and manager dashboard | Top, above the money cards | Hidden |
| Agency page | Top | Hidden |
| Caretaker home | Moved to the top | Keeps "Nothing outstanding" |

It shows only to roles that may view maintenance. A loading failure shows an
error, so it is never mistaken for "nothing open".

### API

`GET /maintenance/open-summary` returns the open count, the new count and the
top five rows, limited to the caller's organisation and, for caretakers, their
assigned properties. Owner-portal users are refused.

### Caretaker notification

A new request also sends an in-app and push notification to caretakers assigned
to that property.

### Plumber

On an assigned or in-progress request, two buttons hand the job to the plumber
from the user's own phone, as the one-time codes do:

- "WhatsApp" opens WhatsApp (`whatsappUrl`).
- "SMS" opens the phone's messaging app (`smsUrl`).

Both fill in the job reference, title, property, unit, priority and due date.
On a computer the SMS link may have nowhere to go. The existing automatic
message stays.

## Tests

- Summary: which statuses count, ordering, five-row limit with full totals.
- Summary: no other organisation's jobs; caretaker limited to assigned
  properties; owner-portal user refused.
- Caretaker notification reaches only that property's caretakers.
- Card: hidden or empty state, error state, links.
- Plumber buttons: when they show, and what each link contains.

## Left to the builder

Component and query names, row layout on a 375px phone, and putting the
vendor's number into the international form WhatsApp links need.
