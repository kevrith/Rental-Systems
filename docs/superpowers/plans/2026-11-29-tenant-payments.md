# Tenant payments: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tenants see how to pay, can submit an M-PESA code for the landlord to accept, and till prompts use the right Daraja parameters.

**Architecture:** The backend works out the payment instructions and returns them with the payment methods. A submitted code is a pending payment that reuses the existing approval queue, with the code held in its own column until accepted. Daraja credentials gain the short code type and store number.

**Tech Stack:** FastAPI, SQLAlchemy async, Alembic, pytest; React 19, TanStack Query, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-29-tenant-payments-design.md`

**Order:** run after `2026-11-29-ui-foundation-tenant-portal.md`; the tenant screen here uses its `ListRow` and `invoiceDisplayStatus` work.

## Global Constraints

- Money goes only to the organisation's own M-Pesa. Never fall back to platform credentials.
- A submitted code changes no balance and issues no receipt until accepted.
- Keep only the code and amount from a pasted message. Never log the message.
- At most 3 waiting claims per tenancy.
- Existing organisations default to short code type `paybill`.
- No Daraja sandbox account yet: till behaviour is tested against a stand-in and must be described as unproven.
- No secrets in code or tests. No emojis; lucide-react icons. Phone-first, 44px targets, no `text-slate-300` or `-400`.
- Commit and push only when Kelvin says. No Claude attribution. The repository is public.
- Run `git status` and `alembic heads` first: other sessions share this folder.
- Backend commands run from `backend/` with `.venv` active and `R2_*` variables blank, as CI does.

## Review Focus

1. The same code reaches the books another way (staff entry or Daraja) while a claim waits: accepting returns 409 and the claim can still be rejected (Task 4).
2. A pasted message holds several code-like strings: the one before "Confirmed" is chosen (Task 3).
3. Another organisation's staff, or another tenant, cannot see or act on a claim (Task 4).
4. A mode is chosen but its number is blank: no card, never an empty value to copy (Task 2).
5. A double tap on "Send": the second submission is refused as a duplicate (Task 3).

---

### Task 1: Store the short code type, store number and claimed code

**Files:**
- Create: `backend/alembic/versions/<rev>_tenant_payment_claims.py` (down revision: the current head, `c7d1a9e4b2f8` today)
- Modify: `backend/app/models/organization.py`, `backend/app/models/billing.py`, `backend/app/schemas/organization.py`, `backend/app/api/v1/endpoints/organizations.py`
- Test: `backend/tests/test_payment_setup.py`

**Interfaces:**
- Produces: `Organization.mpesa_shortcode_type: str` (`'paybill'` or `'till'`, server default `'paybill'`), `Organization.mpesa_store_number: str | None`, `Payment.claimed_code: str | None` (indexed, not unique). `MpesaSetupRequest` and `MpesaSetupStatus` gain `shortcode_type` (default `'paybill'`) and `store_number`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_short_code_type_defaults_to_paybill(owner: Actor) -> None:
    body = (await owner.get("/api/v1/organizations/me/mpesa")).json()
    assert (body["shortcode_type"], body["store_number"]) == ("paybill", None)

async def test_a_till_with_api_access_needs_a_store_number(owner: Actor) -> None:
    payload = {"mode": "automated", "shortcode": "000000", "shortcode_type": "till"}
    assert (await owner.put("/api/v1/organizations/me/mpesa", json=payload)).status_code == 422
    saved = await owner.put("/api/v1/organizations/me/mpesa", json={**payload, "store_number": "000001"})
    assert saved.json()["store_number"] == "000001"
```

- [ ] **Step 2:** `pytest tests/test_payment_setup.py --no-cov`. Expected: FAIL, `shortcode_type` missing.
- [ ] **Step 3:** Add the columns, migration, validator and endpoint fields.
- [ ] **Step 4:** Run the file again, then `alembic upgrade head && alembic downgrade -1 && alembic upgrade head` on a scratch database. Expected: pass, no errors.

### Task 2: Payment instructions for the tenant

**Files:**
- Create: `backend/app/services/payment_instructions.py`
- Modify: `backend/app/schemas/billing.py`, `backend/app/api/v1/endpoints/portal.py` (`portal_payment_methods`)
- Test: `backend/tests/test_payment_instructions.py`

**Interfaces:**
- Produces: `instructions_for(organization, *, unit_number: str | None, tenancy_reference: str | None) -> PaymentInstructions | None`; `PaymentInstructions(kind: Literal['paybill','till','phone'], number: str, account_number: str | None)`; `PortalPaymentMethods.instructions: PaymentInstructions | None`.

Rules: mode `manual` gives `phone` from the phone number. Modes `paybill` and `automated` give `paybill` or `till` from the short code. `account_number` only for paybill: the account label with `{unit}` replaced by the unit number, else the tenancy reference.

- [ ] **Step 1: Write the failing tests** (a `SimpleNamespace` organisation is enough)

```python
@pytest.mark.parametrize("org, expected", [
    (org(mode="manual", phone="0700000000"), ("phone", "0700000000", None)),
    (org(mode="paybill", shortcode="000000"), ("paybill", "000000", "TCY-1")),
    (org(mode="paybill", shortcode="000000", label="House {unit}"), ("paybill", "000000", "House B4")),
    (org(mode="automated", shortcode="000000", type="till"), ("till", "000000", None)),
])
def test_instructions(org, expected):
    found = instructions_for(org, unit_number="B4", tenancy_reference="TCY-1")
    assert (found.kind, found.number, found.account_number) == expected

@pytest.mark.parametrize("empty", [org(mode="manual"), org(mode="paybill"), org(mode="manual", phone="  ")])
def test_nothing_to_show_when_the_number_is_blank(empty):
    assert instructions_for(empty, unit_number="B4", tenancy_reference="TCY-1") is None
```

Also one API test: a portal tenant (`setup_portal` from `tests.test_operations`) gets `instructions.number` from `GET /api/v1/portal/payment-methods` after the owner saves a phone number.

- [ ] **Step 2:** Run the file. Expected: FAIL, module not found.
- [ ] **Step 3:** Implement and wire into the endpoint using the tenant's active tenancy and unit.
- [ ] **Step 4:** Run it again. Expected: pass.

### Task 3: Tenant submits a code

**Files:**
- Create: `backend/app/services/payment_claim_service.py`
- Modify: `backend/app/api/v1/endpoints/portal.py`, `backend/app/schemas/billing.py`
- Test: `backend/tests/test_payment_claims.py`

**Interfaces:**
- Consumes: `Payment.claimed_code`.
- Produces: `extract_code(text: str) -> str | None`; `submit_claim(db, context, *, tenancy, amount: Decimal, text: str) -> Payment`; `POST /api/v1/portal/payment-claims` with `{amount, code_or_message}` returning `PaymentRead` (201). `PaymentRead` gains `claimed_code`.

A claim is `method=MPESA`, `status=PENDING`, `requires_approval=True`, `claimed_code` set, `mpesa_receipt` null, `recorded_by_id` the tenant's user. Errors: no code 422; code already confirmed or already waiting in this organisation 409; fourth waiting claim 409.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("text, code", [
    ("tks1a2b3c4", "TKS1A2B3C4"),
    ("TKS1A2B3C4 Confirmed. Ksh8,000.00 paid to EXAMPLE account AB12CD34EF.", "TKS1A2B3C4"),
    ("Ref AB12CD34EF. TKS1A2B3C4 Confirmed. Ksh8,000.00 sent", "TKS1A2B3C4"),
    ("I paid yesterday", None),
    ("0712345678", None),
])
def test_extract_code(text, code):
    assert extract_code(text) == code
```

API tests, each asserting status codes and state: a claim returns 201 with status `pending` and the tenant's balance unchanged; the same code again returns 409; a code on a confirmed payment returns 409; the fourth waiting claim returns 409; approvers get a `PAYMENT_APPROVAL` notification.

- [ ] **Step 2:** `pytest tests/test_payment_claims.py --no-cov`. Expected: FAIL.
- [ ] **Step 3:** Implement. A code is 10 characters with at least one letter and one digit; prefer the one immediately before "Confirmed". Use `_operator_context` in the route, and audit as `payment.claimed`.
- [ ] **Step 4:** Run again. Expected: pass.

### Task 4: Landlord accepts or rejects

**Files:**
- Modify: `backend/app/services/payment_service.py` (`approve_payment`, `reject_payment`)
- Test: `backend/tests/test_payment_claims.py`

**Interfaces:**
- Consumes: the existing `POST /api/v1/payments/{id}/approve` and `/reject`, `PAYMENT_APPROVE`.

For a claim, accepting moves `claimed_code` into `mpesa_receipt` before `_confirm`; if that code is already used, return 409 and leave the claim waiting. Wording for claims says "M-PESA payment", not "cash"; rejection tells the tenant the reason.

- [ ] **Step 1: Write the failing tests**: accept gives status `confirmed`, `mpesa_receipt` equal to the code, a receipt and a reduced balance; reject gives `cancelled`, balance unchanged, tenant notified with the reason; after staff record the same code (`POST /api/v1/payments` with `method=mpesa`, `reference=<code>`), accept returns 409 and reject still works; `other_owner` gets 404 on accept; existing cash approval tests still pass.
- [ ] **Step 2:** Run. Expected: new tests FAIL.
- [ ] **Step 3:** Branch on `payment.claimed_code` in both functions.
- [ ] **Step 4:** `pytest tests/test_payment_claims.py tests/test_sprint26.py tests/test_billing.py --no-cov`. Expected: pass.

### Task 5: Till prompts

**Files:**
- Modify: `backend/app/services/mpesa_service.py` (`DarajaCredentials`, `credentials_for`, `initiate_stk_push`, `query_status`)
- Test: `backend/tests/test_mpesa_till.py`

**Interfaces:**
- Produces: `DarajaCredentials.shortcode_type: str = "paybill"`, `store_number: str | None = None`, and property `business_short_code: str` (store number for a till, else short code). `credentials_for` returns `None` for a till without a store number.

- [ ] **Step 1: Write the failing tests**: replace `httpx.AsyncClient.post` and `_access_token` with stand-ins that record the JSON. For a till (`shortcode="000000"`, `store_number="000001"`): `TransactionType == "CustomerBuyGoodsOnline"`, `BusinessShortCode == "000001"`, `PartyB == "000000"`, and the password decodes to a string starting `000001`; `query_status` sends `BusinessShortCode == "000001"`. For a paybill: `CustomerPayBillOnline`, `BusinessShortCode == PartyB == "000000"`.
- [ ] **Step 2:** Run. Expected: till cases FAIL, paybill passes.
- [ ] **Step 3:** Use `business_short_code` in `_password` and both requests.
- [ ] **Step 4:** Run. Expected: pass.

### Task 6: Tenant screen, approval panel and settings

**Files:**
- Create: `frontend/src/features/portal/HowToPay.tsx`, `HowToPay.test.tsx`
- Modify: `frontend/src/api/types.ts`, `frontend/src/api/index.ts`, `PortalHomePage.tsx`, `features/payments/PendingApprovalPanel.tsx`, `features/settings/MpesaSettingsPage.tsx`, `frontend/e2e/tenant-portal.spec.ts`

**Interfaces:**
- Produces: `HowToPay({ instructions, amount }: { instructions: PaymentInstructions; amount: string })`; `portalApi.claimPayment({ amount, code_or_message })`.

Card values and steps are the spec's table: Pay Bill (business number, account number), Buy Goods and Services (till number), Send Money (number). Each value has a copy button named `Copy <label>`. "I have paid" opens a dialog with amount (prefilled with the balance) and a text box, and says the landlord checks it before the balance changes.

- [ ] **Step 1: Write the failing tests**

```tsx
it.each([
  ['paybill', ['Pay Bill', 'Business number', 'Account number']],
  ['till', ['Buy Goods and Services', 'Till number']],
  ['phone', ['Send Money', 'Phone number']],
])('shows the %s steps', (kind, texts) => { /* render and expect each text */ })

it('copies a value', async () => { /* click 'Copy Business number'; expect writeText('000000') */ })
it('submits the pasted message and says it is waiting', async () => { /* expect claimPayment called with the text; expect 'Waiting for your landlord to check' */ })
```

- [ ] **Step 2:** `npx vitest run src/features/portal`. Expected: FAIL.
- [ ] **Step 3:** Build the card and dialog inside the tenant home. The M-Pesa prompt button stays first when `methods.mpesa`. A claim in the payment list shows `Waiting` while `requires_approval`. The approval panel shows the claimed code, "sent by tenant", and drops cash-only wording. Settings gain paybill or till, the store number for an automated till, and show the saved details back.
- [ ] **Step 4:** `npx vitest run && npx tsc -b && npx oxlint && npm run build`. Expected: pass.
- [ ] **Step 5:** Extend the browser spec with mocked instructions at 320, 375 and 1280; assert no sideways scroll; screenshot and send to Kelvin.

### Task 7: Full gates

- [ ] **Step 1:** Run `/gates`. Expected: every gate passes and coverage stays at or above 66%.
- [ ] **Step 2:** Report to Kelvin, saying that till prompts are untested against Safaricom.
