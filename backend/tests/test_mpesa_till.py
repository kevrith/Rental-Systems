"""A till and a paybill take different Daraja parameters.

Safaricom is stood in for: these check what would be sent. The till case has not
been run against Daraja itself.
"""

import base64
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.services import mpesa_service
from app.services.mpesa_service import DarajaCredentials


def credentials(**overrides: Any) -> DarajaCredentials:
    values: dict[str, Any] = {
        "organization_id": uuid.uuid4(),
        "consumer_key": "key",
        "consumer_secret": "secret",
        "shortcode": "000000",
        "passkey": "passkey",
    }
    return DarajaCredentials(**{**values, **overrides})


TILL = {"shortcode_type": "till", "store_number": "000001"}


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """Every JSON body that would have gone to Safaricom."""
    bodies: list[dict] = []

    async def fake_token(creds) -> str:
        return "token"

    async def fake_post(self, url, *, json, headers) -> httpx.Response:
        bodies.append(json)
        return httpx.Response(
            200,
            json={"ResponseCode": "0", "CheckoutRequestID": "ws_CO_1", "MerchantRequestID": "m-1"},
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(mpesa_service, "_access_token", fake_token)
    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    return bodies


async def push(creds: DarajaCredentials) -> None:
    await mpesa_service.initiate_stk_push(
        creds,
        phone_number="+254700000000",
        amount=Decimal("8000"),
        account_reference="TCY-1",
        description="Rent",
        payment_id=uuid.uuid4(),
    )


def decoded(body: dict) -> str:
    return base64.b64decode(body["Password"]).decode()


async def test_a_till_prompt_uses_buy_goods_and_the_store_number(sent: list[dict]) -> None:
    await push(credentials(**TILL))

    body = sent[0]
    assert body["TransactionType"] == "CustomerBuyGoodsOnline"
    assert (body["BusinessShortCode"], body["PartyB"]) == ("000001", "000000")
    assert decoded(body).startswith("000001passkey")


async def test_a_paybill_prompt_is_unchanged(sent: list[dict]) -> None:
    await push(credentials())

    body = sent[0]
    assert body["TransactionType"] == "CustomerPayBillOnline"
    assert (body["BusinessShortCode"], body["PartyB"]) == ("000000", "000000")
    assert decoded(body).startswith("000000passkey")


@pytest.mark.parametrize("overrides, business", [(TILL, "000001"), ({}, "000000")])
async def test_the_status_query_asks_about_the_same_business(
    sent: list[dict], overrides: dict, business: str
) -> None:
    await mpesa_service.query_status(credentials(**overrides), "ws_CO_1")

    assert sent[0]["BusinessShortCode"] == business
    assert decoded(sent[0]).startswith(f"{business}passkey")
