"""What a tenant is told about how to pay their landlord.

Rent goes to the landlord's own M-Pesa, so this reads only what the landlord has
entered. Where nothing usable is entered it returns None: showing an empty or
guessed number would send someone's rent to the wrong place.
"""

from app.models.organization import MpesaCollectionMode, Organization
from app.schemas.billing import PaymentInstructions


def instructions_for(
    organization: Organization, *, unit_number: str | None, tenancy_reference: str | None
) -> PaymentInstructions | None:
    if organization.mpesa_collection_mode == MpesaCollectionMode.MANUAL:
        phone = (organization.mpesa_phone_number or "").strip()
        return PaymentInstructions(kind="phone", number=phone) if phone else None

    number = (organization.mpesa_shortcode or "").strip()
    if not number:
        return None
    if organization.mpesa_shortcode_type == "till":
        return PaymentInstructions(kind="till", number=number)

    label = (organization.mpesa_account_label or "").strip()
    account = label.replace("{unit}", unit_number or "") if label else tenancy_reference
    return PaymentInstructions(kind="paybill", number=number, account_number=account or None)
