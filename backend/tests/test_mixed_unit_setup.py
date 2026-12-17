"""Setting up a property's units in one request, each with its own type and rent."""

from tests.conftest import Actor
from tests.test_portfolio import make_property, make_unit

URL = "/api/v1/units/bulk-mixed"


def row(number: str, unit_type: str = "Bedsitter", rent: str = "8000", **extra) -> dict:
    return {
        "unit_number": number,
        "unit_type": unit_type,
        "monthly_rent": rent,
        "deposit_amount": rent,
        **extra,
    }


async def unit_numbers(actor: Actor, property_id: str) -> list[str]:
    listed = await actor.get(f"/api/v1/properties/{property_id}/units")
    assert listed.status_code == 200
    return sorted(u["unit_number"] for u in listed.json())


async def test_mixed_types_keep_their_own_rent_in_order(owner: Actor) -> None:
    record = await make_property(owner)

    response = await owner.post(
        URL,
        json={
            "property_id": record["id"],
            "units": [
                row("A01", "Bedsitter", "8000"),
                row("A02", "1 bedroom", "14000"),
                row("A03", "Bedsitter", "8000"),
            ],
        },
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] == 3
    units = body["units"]
    assert [u["unit_number"] for u in units] == ["A01", "A02", "A03"]
    assert [u["unit_type"] for u in units] == ["Bedsitter", "1 bedroom", "Bedsitter"]
    assert units[1]["monthly_rent"] == "14000.00"
    assert units[1]["deposit_amount"] == "14000.00"
    assert all(u["status"] == "vacant" for u in units)
    references = {u["reference_code"] for u in units}
    assert len(references) == 3
    assert all(code.startswith("UNT-") for code in references)


async def test_a_clash_with_an_existing_unit_creates_nothing(owner: Actor) -> None:
    record = await make_property(owner)
    await make_unit(owner, record["id"], unit_number="A02")

    response = await owner.post(
        URL, json={"property_id": record["id"], "units": [row("A01"), row("A02"), row("A03")]}
    )

    assert response.status_code == 409
    assert "A02" in response.json()["detail"]
    assert await unit_numbers(owner, record["id"]) == ["A02"]


async def test_a_clash_with_an_archived_unit_is_refused(owner: Actor) -> None:
    record = await make_property(owner)
    unit = await make_unit(owner, record["id"], unit_number="A01")
    assert (await owner.delete(f"/api/v1/units/{unit['id']}")).status_code == 200

    response = await owner.post(URL, json={"property_id": record["id"], "units": [row("A01")]})

    assert response.status_code == 409
    assert "A01" in response.json()["detail"]


async def test_repeated_names_in_one_request_are_refused(owner: Actor) -> None:
    record = await make_property(owner)

    response = await owner.post(
        URL, json={"property_id": record["id"], "units": [row("A01"), row("A02"), row("A01")]}
    )

    assert response.status_code == 422
    assert "Repeated unit names" in response.text
    assert await unit_numbers(owner, record["id"]) == []


async def test_names_are_trimmed_and_blank_names_refused(owner: Actor) -> None:
    record = await make_property(owner)

    created = await owner.post(URL, json={"property_id": record["id"], "units": [row(" A01 ")]})
    assert created.status_code == 201, created.text
    assert created.json()["units"][0]["unit_number"] == "A01"

    blank = await owner.post(URL, json={"property_id": record["id"], "units": [row("   ")]})
    assert blank.status_code == 422

    repeat = await owner.post(URL, json={"property_id": record["id"], "units": [row(" B01"), row("B01")]})
    assert repeat.status_code == 422
    assert "Repeated unit names" in repeat.text


async def test_empty_and_oversized_lists_are_refused(owner: Actor) -> None:
    record = await make_property(owner)

    empty = await owner.post(URL, json={"property_id": record["id"], "units": []})
    assert empty.status_code == 422

    too_many = [row(f"U{index}") for index in range(501)]
    oversized = await owner.post(URL, json={"property_id": record["id"], "units": too_many})
    assert oversized.status_code == 422
    assert await unit_numbers(owner, record["id"]) == []


async def test_another_organisations_property_is_not_reachable(owner: Actor, other_owner: Actor) -> None:
    record = await make_property(owner)

    response = await other_owner.post(URL, json={"property_id": record["id"], "units": [row("A01")]})

    assert response.status_code == 403
    assert await unit_numbers(owner, record["id"]) == []
