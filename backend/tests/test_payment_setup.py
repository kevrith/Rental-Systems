"""How a landlord records whether a short code is a paybill or a till."""

from tests.conftest import Actor

URL = "/api/v1/organizations/me/mpesa"


async def test_short_code_type_defaults_to_paybill(owner: Actor) -> None:
    body = (await owner.get(URL)).json()

    assert (body["shortcode_type"], body["store_number"]) == ("paybill", None)


async def test_a_till_with_api_access_needs_a_store_number(owner: Actor) -> None:
    payload = {"mode": "automated", "shortcode": "000000", "shortcode_type": "till"}

    assert (await owner.put(URL, json=payload)).status_code == 422

    saved = await owner.put(URL, json={**payload, "store_number": "000001"})
    assert saved.status_code == 200, saved.text
    assert (saved.json()["shortcode_type"], saved.json()["store_number"]) == ("till", "000001")


async def test_a_till_without_api_access_needs_no_store_number(owner: Actor) -> None:
    saved = await owner.put(URL, json={"mode": "paybill", "shortcode": "000000", "shortcode_type": "till"})

    assert saved.status_code == 200, saved.text
