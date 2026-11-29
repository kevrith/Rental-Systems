"""A tenant says they have paid, and the landlord checks before it counts."""

import uuid
from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.audit import AuditLog
from app.models.billing import Payment
from app.models.notification import Notification, NotificationType
from app.services.payment_claim_service import extract_code
from tests.conftest import Actor
from tests.test_billing import daraja_callback
from tests.test_operations import setup_portal

CLAIMS = "/api/v1/portal/payment-claims"


def new_code() -> str:
    """Ten characters with a letter and a digit, unique across the shared test database."""
    return f"T{uuid.uuid4().hex[:8].upper()}7"


@pytest.mark.parametrize(
    "text, code",
    [
        ("tks1a2b3c4", "TKS1A2B3C4"),
        ("  TKS1A2B3C4  ", "TKS1A2B3C4"),
        ("TKS1A2B3C4 Confirmed. Ksh8,000.00 paid to EXAMPLE account AB12CD34EF.", "TKS1A2B3C4"),
        ("Ref AB12CD34EF. TKS1A2B3C4 Confirmed. Ksh8,000.00 sent", "TKS1A2B3C4"),
        ("I paid yesterday", None),
        ("0712345678", None),
        ("ABCDEFGHIJ", None),
        ("", None),
    ],
)
def test_extract_code(text: str, code: str | None) -> None:
    assert extract_code(text) == code


async def tenant_owing(owner: Actor, client: AsyncClient, db) -> tuple[Actor, dict]:
    tenant, setup = await setup_portal(owner, client, db)
    invoice = await owner.post("/api/v1/invoices/generate", json={"tenancy_id": setup["tenancy"]["id"]})
    assert invoice.status_code == 201, invoice.text
    return tenant, setup


async def balance_of(tenant: Actor) -> Decimal:
    return Decimal(str((await tenant.get("/api/v1/portal/home")).json()["balance"]))


async def test_a_claim_waits_and_changes_nothing(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _ = await tenant_owing(owner, client, db)
    before = await balance_of(tenant)
    code = new_code()

    response = await tenant.post(
        CLAIMS, json={"amount": "8000", "code_or_message": f"{code} Confirmed. Ksh8,000.00 paid"}
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert (body["status"], body["requires_approval"], body["claimed_code"]) == ("pending", True, code)
    assert body["mpesa_receipt"] is None
    assert await balance_of(tenant) == before
    stored = await db.get(Payment, uuid.UUID(body["id"]))
    # Only the code and amount are kept from what was pasted.
    assert "Confirmed" not in f"{stored.notes} {stored.claimed_code} {stored.failure_reason}"


async def test_approvers_are_told_about_a_claim(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _ = await tenant_owing(owner, client, db)

    claim = (await tenant.post(CLAIMS, json={"amount": "8000", "code_or_message": new_code()})).json()

    told = await db.scalars(
        select(Notification).where(
            Notification.user_id == uuid.UUID(owner.user["id"]),
            Notification.notification_type == NotificationType.PAYMENT_APPROVAL,
            Notification.entity_id == uuid.UUID(claim["id"]),
        )
    )
    assert list(told)


async def test_a_message_without_a_code_is_refused(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _ = await tenant_owing(owner, client, db)

    response = await tenant.post(CLAIMS, json={"amount": "8000", "code_or_message": "I paid yesterday"})

    assert response.status_code == 422


async def test_the_same_code_cannot_wait_twice(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _ = await tenant_owing(owner, client, db)
    payload = {"amount": "8000", "code_or_message": new_code()}
    assert (await tenant.post(CLAIMS, json=payload)).status_code == 201

    assert (await tenant.post(CLAIMS, json=payload)).status_code == 409


async def test_a_code_already_confirmed_is_refused(owner: Actor, client: AsyncClient, db) -> None:
    tenant, setup = await tenant_owing(owner, client, db)
    code = new_code()
    recorded = await owner.post(
        "/api/v1/payments",
        json={
            "tenancy_id": setup["tenancy"]["id"],
            "amount": "1000",
            "payment_date": date.today().isoformat(),
            "method": "mpesa",
            "reference": code,
        },
    )
    assert recorded.status_code == 201, recorded.text

    response = await tenant.post(CLAIMS, json={"amount": "1000", "code_or_message": code})

    assert response.status_code == 409


async def test_only_three_claims_can_wait_at_once(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _ = await tenant_owing(owner, client, db)
    for _ in range(3):
        sent = await tenant.post(CLAIMS, json={"amount": "100", "code_or_message": new_code()})
        assert sent.status_code == 201, sent.text

    fourth = await tenant.post(CLAIMS, json={"amount": "100", "code_or_message": new_code()})

    assert fourth.status_code == 409


async def test_staff_cannot_use_the_tenant_claim_route(owner: Actor) -> None:
    response = await owner.post(CLAIMS, json={"amount": "100", "code_or_message": new_code()})

    assert response.status_code in (401, 403)


# -------------------------------------------------------- the landlord decides


async def sent_claim(owner: Actor, client: AsyncClient, db) -> tuple[Actor, dict, dict]:
    tenant, setup = await tenant_owing(owner, client, db)
    response = await tenant.post(CLAIMS, json={"amount": "8000", "code_or_message": new_code()})
    assert response.status_code == 201, response.text
    return tenant, setup, response.json()


async def test_accepting_a_claim_counts_the_money(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _, claim = await sent_claim(owner, client, db)
    before = await balance_of(tenant)

    response = await owner.post(f"/api/v1/payments/{claim['id']}/approve", json={})

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["status"], body["mpesa_receipt"]) == ("confirmed", claim["claimed_code"])
    assert body["receipt"]["reference_code"].startswith("RCT-")
    assert await balance_of(tenant) == before - Decimal("8000")


async def test_rejecting_a_claim_changes_nothing_and_tells_the_tenant_why(
    owner: Actor, client: AsyncClient, db
) -> None:
    tenant, _, claim = await sent_claim(owner, client, db)
    before = await balance_of(tenant)

    response = await owner.post(
        f"/api/v1/payments/{claim['id']}/reject", json={"reason": "No such M-Pesa message"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    assert await balance_of(tenant) == before
    told = await db.scalars(
        select(Notification).where(
            Notification.entity_id == uuid.UUID(claim["id"]),
            Notification.tenant_id.is_not(None),
        )
    )
    bodies = [n.body for n in told]
    assert any("No such M-Pesa message" in body for body in bodies)
    assert not any("cash" in body.lower() for body in bodies)


async def test_a_code_recorded_another_way_cannot_be_accepted_twice(
    owner: Actor, client: AsyncClient, db
) -> None:
    tenant, setup, claim = await sent_claim(owner, client, db)
    recorded = await owner.post(
        "/api/v1/payments",
        json={
            "tenancy_id": setup["tenancy"]["id"],
            "amount": "8000",
            "payment_date": date.today().isoformat(),
            "method": "mpesa",
            "reference": claim["claimed_code"],
        },
    )
    assert recorded.status_code == 201, recorded.text
    after_recording = await balance_of(tenant)

    accept = await owner.post(f"/api/v1/payments/{claim['id']}/approve", json={})

    assert accept.status_code == 409, accept.text
    assert await balance_of(tenant) == after_recording
    # The claim is still waiting, so it can be cleared away.
    reject = await owner.post(f"/api/v1/payments/{claim['id']}/reject", json={"reason": "Already recorded"})
    assert reject.status_code == 200, reject.text


async def test_another_organisation_cannot_see_or_decide_a_claim(
    owner: Actor, other_owner: Actor, client: AsyncClient, db
) -> None:
    _, _, claim = await sent_claim(owner, client, db)

    waiting = (await other_owner.get("/api/v1/payments/pending-approval")).json()
    assert claim["id"] not in {row["id"] for row in waiting}
    assert (await other_owner.post(f"/api/v1/payments/{claim['id']}/approve", json={})).status_code == 403
    refused = await other_owner.post(f"/api/v1/payments/{claim['id']}/reject", json={"reason": "not mine"})
    assert refused.status_code == 403


async def test_a_tenant_cannot_accept_their_own_claim(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _, claim = await sent_claim(owner, client, db)

    response = await tenant.post(f"/api/v1/payments/{claim['id']}/approve", json={})

    assert response.status_code == 403


# -------------------------------------------- the same money must count only once


async def prompt_paid_and_confirmed_by_polling(tenant: Actor) -> str:
    """An app prompt confirmed by the status check, which learns no M-Pesa code."""
    pushed = await tenant.post("/api/v1/portal/pay", json={"amount": "8000"})
    assert pushed.status_code == 202, pushed.text
    payment_id = pushed.json()["payment_id"]
    status = (await tenant.get(f"/api/v1/portal/payments/{payment_id}/status")).json()
    assert (status["status"], status["mpesa_receipt"]) == ("confirmed", None)
    return payment_id


async def test_a_late_callback_still_records_the_code(owner: Actor, client: AsyncClient, db) -> None:
    tenant, _ = await tenant_owing(owner, client, db)
    payment_id = await prompt_paid_and_confirmed_by_polling(tenant)
    payment = await db.get(Payment, uuid.UUID(payment_id))
    code = new_code()

    callback = await client.post(
        "/api/v1/mpesa/callback",
        json=daraja_callback(payment.mpesa_checkout_request_id, code, 8000),
    )

    assert callback.status_code == 200
    await db.refresh(payment)
    assert payment.mpesa_receipt == code
    # With the code on record, the tenant cannot send it again as a claim.
    again = await tenant.post(CLAIMS, json={"amount": "8000", "code_or_message": code})
    assert again.status_code == 409


async def test_a_claim_for_money_already_counted_without_a_code_cannot_be_accepted(
    owner: Actor, client: AsyncClient, db
) -> None:
    tenant, _ = await tenant_owing(owner, client, db)
    await prompt_paid_and_confirmed_by_polling(tenant)
    counted_once = await balance_of(tenant)
    claim = (await tenant.post(CLAIMS, json={"amount": "8000", "code_or_message": new_code()})).json()

    accept = await owner.post(f"/api/v1/payments/{claim['id']}/approve", json={})

    assert accept.status_code == 409, accept.text
    assert await balance_of(tenant) == counted_once


async def test_a_claim_waits_for_a_prompt_that_is_still_in_flight(
    owner: Actor, client: AsyncClient, db
) -> None:
    tenant, _ = await tenant_owing(owner, client, db)
    assert (await tenant.post("/api/v1/portal/pay", json={"amount": "8000"})).status_code == 202
    claim = (await tenant.post(CLAIMS, json={"amount": "8000", "code_or_message": new_code()})).json()

    accept = await owner.post(f"/api/v1/payments/{claim['id']}/approve", json={})

    assert accept.status_code == 409, accept.text


async def test_someone_elses_claim_does_not_block_the_real_payer(
    owner: Actor, client: AsyncClient, db
) -> None:
    mistaken, _ = await tenant_owing(owner, client, db)
    payer, _ = await tenant_owing(owner, client, db)
    code = new_code()
    first = await mistaken.post(CLAIMS, json={"amount": "8000", "code_or_message": code})
    assert first.status_code == 201, first.text

    second = await payer.post(CLAIMS, json={"amount": "8000", "code_or_message": code})

    assert second.status_code == 201, second.text
    accepted = await owner.post(f"/api/v1/payments/{second.json()['id']}/approve", json={})
    assert accepted.status_code == 200, accepted.text
    # The code now belongs to the payment that was accepted, once.
    other = await owner.post(f"/api/v1/payments/{first.json()['id']}/approve", json={})
    assert other.status_code == 409


async def test_changing_where_tenants_pay_is_audited(owner: Actor, db) -> None:
    saved = await owner.put(
        "/api/v1/organizations/me/mpesa", json={"mode": "manual", "phone_number": "0700000000"}
    )
    assert saved.status_code == 200, saved.text

    entry = await db.scalar(
        select(AuditLog)
        .where(
            AuditLog.organization_id == uuid.UUID(owner.user["organization_id"]),
            AuditLog.action == "organization.mpesa_setup_changed",
        )
        .order_by(AuditLog.created_at.desc())
        .limit(1)
    )
    assert entry.changes["phone_number"] == "0700000000"
    for key in ("shortcode_type", "store_number", "account_label"):
        assert key in entry.changes
