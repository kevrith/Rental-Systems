"""What a tenant is told about how to pay their landlord."""

from types import SimpleNamespace

import pytest
from httpx import AsyncClient

from app.models.organization import MpesaCollectionMode
from app.services.payment_instructions import instructions_for
from tests.conftest import Actor
from tests.test_operations import setup_portal


def org(mode: str, shortcode=None, phone=None, label=None, type_="paybill") -> SimpleNamespace:
    return SimpleNamespace(
        mpesa_collection_mode=MpesaCollectionMode(mode),
        mpesa_shortcode=shortcode,
        mpesa_shortcode_type=type_,
        mpesa_phone_number=phone,
        mpesa_account_label=label,
    )


@pytest.mark.parametrize(
    "organization, expected",
    [
        (org("manual", phone="0700000000"), ("phone", "0700000000", None)),
        (org("paybill", shortcode="000000"), ("paybill", "000000", "TCY-1")),
        (org("paybill", shortcode="000000", label="House {unit}"), ("paybill", "000000", "House B4")),
        (org("paybill", shortcode="000000", label="0123456789"), ("paybill", "000000", "0123456789")),
        (org("automated", shortcode="000000", type_="till"), ("till", "000000", None)),
    ],
)
def test_instructions(organization, expected) -> None:
    found = instructions_for(organization, unit_number="B4", tenancy_reference="TCY-1")

    assert (found.kind, found.number, found.account_number) == expected


@pytest.mark.parametrize(
    "organization", [org("manual"), org("paybill"), org("manual", phone="  "), org("automated")]
)
def test_nothing_to_show_when_the_number_is_blank(organization) -> None:
    assert instructions_for(organization, unit_number="B4", tenancy_reference="TCY-1") is None


async def test_a_portal_tenant_is_given_the_landlords_number(owner: Actor, client: AsyncClient, db) -> None:
    tenant_actor, _ = await setup_portal(owner, client, db)
    saved = await owner.put(
        "/api/v1/organizations/me/mpesa", json={"mode": "manual", "phone_number": "0700000000"}
    )
    assert saved.status_code == 200, saved.text

    methods = (await tenant_actor.get("/api/v1/portal/payment-methods")).json()

    assert methods["instructions"] == {"kind": "phone", "number": "0700000000", "account_number": None}
