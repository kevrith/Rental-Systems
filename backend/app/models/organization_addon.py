"""Add-ons a customer has been switched on for (see `app.core.plans.ADDONS`)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Index, Numeric, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.models.base import OrgScopedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class OrganizationAddon(OrgScopedMixin, UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "organization_addons"
    __table_args__ = (
        # One running copy of each add-on per organisation. Ended rows are kept
        # as history, so the same add-on can be switched on again later.
        Index(
            "uq_organization_addons_active",
            "organization_id",
            "addon",
            unique=True,
            postgresql_where=text("ended_on IS NULL"),
        ),
    )

    # A key of `ADDONS`, checked in code so a new add-on needs no migration.
    addon: Mapped[str] = mapped_column(String(32), nullable=False)
    # The monthly price when it was switched on: a later price change never
    # reaches a customer who was told the old one.
    monthly_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    started_on: Mapped[date] = mapped_column(Date, nullable=False)
    ended_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    added_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
