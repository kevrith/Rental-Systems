# How tenants pay: instructions, confirmation codes and till prompts

Status: approved by Kelvin on 2026-11-29. Nothing described here is built.

## Why

A tenant should always know how to pay their landlord, with money going straight
to the landlord's own M-Pesa.

## What is wrong today

- The M-Pesa settings promise that tenants are shown the paybill, till or phone
  number. The tenant portal never shows it.
- Without Daraja credentials or bank details, the tenant only reads "pay the way
  you normally do".
- The M-Pesa prompt always uses the paybill transaction type. A till needs a
  different type and its store number.
- The app does not record whether a short code is a paybill or a till.

## What already works

Each organisation has its own Daraja credentials, encrypted, and prompts are
sent against its own short code. RentFlow never holds rent. One organisation has
one M-Pesa account: an agency's owners cannot each have their own.

## Goals

1. Every tenant whose landlord has entered payment details sees how to pay, with
   each value copyable.
2. A tenant who paid can submit the confirmation code, and the landlord can
   accept or reject it.
3. The M-Pesa prompt works for tills as well as paybills.

## Non-goals

- Checking codes with Safaricom automatically (later, see below).
- Recording direct paybill or till payments automatically (C2B).
- QR codes and payment links.
- Per-owner M-Pesa accounts within an agency.
- Holding or moving money.

## Approaches considered

| Approach | Trade-off | Outcome |
|---|---|---|
| Instructions and submitted codes, plus till prompts | Works for every landlord now; manual codes need a landlord's check | Chosen |
| Wait for Safaricom checking and QR codes | Less typing for landlords; needs credentials and approval most do not have | Later |
| Platform collects on one paybill and pays landlords out | One integration; RentFlow would hold other people's money | Rejected |

## Design

### How to pay card

On the tenant home, under the balance:

```
How to pay                                   Amount  KES 8,000   [copy]
Pay Bill     Business number  000000                             [copy]
             Account number   B4                                 [copy]
M-PESA > Lipa na M-PESA > Pay Bill, then enter the numbers above.
[I have paid]
```

| Landlord's setting | Shown | Steps |
|---|---|---|
| Paybill | Business number, account number | Lipa na M-PESA, Pay Bill |
| Till | Till number | Lipa na M-PESA, Buy Goods and Services |
| Phone number | Number | Send Money |

- The amount is the current balance.
- With Daraja credentials, the "Pay with M-Pesa" button stays first and these
  instructions are a secondary choice.
- With nothing entered, today's sentence stays, and the landlord sees a prompt in
  settings to add details.
- Account number: the landlord's `account label` if set, with `{unit}` replaced
  by the unit number; otherwise the tenancy reference.

### "I have paid"

- The tenant enters the amount and the confirmation code, or pastes the whole
  M-PESA message and the code is picked out of it.
- This creates a **waiting** payment. The balance does not change and no receipt
  is issued.
- Landlords, and staff allowed to approve payments, see it in the waiting list
  with the tenant, unit, amount and code, and are notified. They check their own
  M-PESA message or statement, then accept or reject with a reason.
- Accepting records the payment in the normal way: balance, receipt and message
  to the tenant. Rejecting tells the tenant why.
- A code already confirmed cannot be submitted. A tenant's unconfirmed code is
  kept apart from the confirmed receipt field, so a typing mistake or a false
  claim cannot block a real payment.
- At most three claims per tenancy can be waiting at once.
- A pasted message is never treated as proof, since anyone can type one. Only the
  code and amount are kept.

### Till prompts

- M-Pesa settings ask: paybill or till. A till with API access also asks for its
  store number.
- A paybill prompt is unchanged. A till prompt uses `CustomerBuyGoodsOnline`,
  the store number as the business short code and the till as the receiving
  party.
- Existing organisations default to paybill, which matches today's behaviour.

### Data

One migration: the short code type, the till's store number, and the submitted
code on a payment.

## Risks and limits

- **No Safaricom sandbox account yet.** The till change can be tested against a
  stand-in, but it is unproven until tried with real Daraja credentials. Do not
  tell a till landlord it works before then. A sandbox account is free at
  developer.safaricom.co.ke; production needs the landlord's own approval.
- A wrong number in settings sends rent to a stranger. Saving payment details
  shows them back for confirmation and stays audited.

## Later: checking a code with Safaricom

Safaricom's Transaction Status API can look up a receipt code. It needs the
landlord's Daraja app and an API operator allowed to query transactions; the app
already stores an initiator name and security credential. It cannot work for a
landlord with only a phone number. What it returns, and whether it is enough to
accept a payment without a person, must be confirmed in the sandbox first.

## Done when

- Each of the three settings shows the right instructions on a phone.
- A submitted code changes nothing until accepted; tests cover accept, reject,
  duplicates and the limit.
- A till prompt sends the till parameters; a paybill prompt is unchanged.
- Quality gates pass, and screenshots are reviewed.

## Left to the builder

Component structure, exact wording, and how a code is picked out of a message.
