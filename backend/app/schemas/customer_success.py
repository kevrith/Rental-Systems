import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

from app.core.access import AccessSource, AccessState
from app.models.customer_success import (
    FeatureRequestStatus,
    HealthTrend,
    MilestoneKey,
    NpsTrigger,
    ReferralStatus,
    SupportRequestStatus,
)
from app.models.organization import SubscriptionPlan
from app.models.subscription import BillingInterval, SubscriptionInvoiceStatus


class OnboardingProgressRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    added_property: bool
    added_units: bool
    invited_caretaker: bool
    added_tenant: bool
    setup_payment: bool
    dismissed_at: datetime | None
    completed_at: datetime | None


class OnboardingStepUpdate(BaseModel):
    step: str = Field(pattern="^(added_property|added_units|invited_caretaker|added_tenant|setup_payment)$")


# Where a tutorial video may be hosted. An allowlist rather than a free
# string: the frontend picks an embed player from this, and accepting an
# arbitrary provider would mean accepting an arbitrary iframe source.
VIDEO_PROVIDERS = ("youtube", "vimeo")


class HelpArticleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    slug: str
    title: str
    body: str
    category: str
    is_published: bool
    sort_order: int
    video_url: str | None = None
    video_duration_seconds: int | None = None
    video_thumbnail_url: str | None = None
    video_provider: str | None = None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def has_video(self) -> bool:
        return bool(self.video_url)


class HelpArticleWrite(BaseModel):
    slug: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=2, max_length=255)
    # Still required on a video article: text is searchable, works on a metered
    # connection, and is what most of this product's audience will actually
    # read (Module 24).
    body: str = Field(min_length=1)
    category: str = Field(min_length=2, max_length=100)
    is_published: bool = True
    # Omitted means "the server decides": a new article is appended to the end
    # of the knowledge base, an edited one keeps the position it already has.
    # A caller that sends a number is placing the article deliberately.
    sort_order: int | None = Field(default=None, ge=0, le=1_000_000)

    video_url: str | None = Field(default=None, max_length=1024)
    video_duration_seconds: int | None = Field(default=None, ge=1, le=36000)
    video_thumbnail_url: str | None = Field(default=None, max_length=1024)
    video_provider: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _check_video(self) -> "HelpArticleWrite":
        if self.video_url is None:
            return self
        if not self.video_url.startswith("https://"):
            raise ValueError("A tutorial video URL must be https")
        if self.video_provider not in VIDEO_PROVIDERS:
            raise ValueError(f"video_provider must be one of: {', '.join(VIDEO_PROVIDERS)}")
        return self


class SupportRequestCreate(BaseModel):
    subject: str = Field(min_length=2, max_length=255)
    message: str = Field(min_length=1, max_length=5000)


class SupportRequestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    subject: str
    message: str
    status: SupportRequestStatus
    created_at: datetime


class ReferralRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    referred_email: str
    status: ReferralStatus
    credit_granted_at: datetime | None
    created_at: datetime


class ReferralCreate(BaseModel):
    referred_email: str = Field(min_length=5, max_length=255)


class ReferralSummary(BaseModel):
    code: str
    referral_link: str
    credit_months: int
    referrals: list[ReferralRead]


class OrganizationPlanUpdate(BaseModel):
    plan: SubscriptionPlan
    # Enterprise's negotiated document-vault storage cap, in bytes — every
    # other plan's cap comes from a fixed table
    # (`file_service.PLAN_STORAGE_LIMITS_GB`) and has no per-org override.
    # Omit to leave the existing value alone; pass null to clear it back to
    # the plan default.
    storage_limit_bytes: int | None = Field(default=None)


class GiftRequest(BaseModel):
    duration: Literal["year", "forever"]
    reason: str = Field(min_length=5, max_length=300)


class AddonStateRead(BaseModel):
    """One add-on as staff see it for one organisation."""

    model_config = ConfigDict(from_attributes=True)

    key: str
    name: str
    monthly: Decimal
    included: bool
    active: bool
    started_on: date | None
    added_by_name: str | None


class GiftEndRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class PaymentRequest(BaseModel):
    """Money a customer paid RentFlow directly, as staff entered it."""

    plan: SubscriptionPlan
    interval: BillingInterval
    months: int = Field(default=1, ge=1, le=12)  # monthly only; a year is a year
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: Literal["mpesa", "bank", "cash"]
    reference: str | None = Field(default=None, max_length=100)
    received_on: date


class PaymentPreviewRead(BaseModel):
    period_start: date
    period_end: date
    access_until: date
    grace_ends_on: date


class PaymentVoidRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=300)


class SubscriptionPaymentRead(BaseModel):
    id: uuid.UUID
    reference_code: str
    source: str
    method: str | None
    external_reference: str | None
    amount: Decimal
    plan: SubscriptionPlan | None
    period_start: date
    period_end: date
    received_on: date | None
    status: SubscriptionInvoiceStatus
    void_reason: str | None
    recorded_by_name: str | None
    can_void: bool


class AccessRead(BaseModel):
    """How long an account can add and change data, and why."""

    access_state: AccessState
    access_source: AccessSource
    access_until: date | None
    grace_ends_on: date | None


class NpsPendingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    trigger_event: NpsTrigger


class NpsResponseCreate(BaseModel):
    score: int = Field(ge=0, le=10)
    comment: str | None = Field(default=None, max_length=2000)


class MilestoneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    milestone_key: MilestoneKey
    reached_at: datetime
    acknowledged_at: datetime | None


class FeatureRequestRead(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    status: FeatureRequestStatus
    vote_count: int
    voted_by_me: bool
    created_at: datetime


class FeatureRequestCreate(BaseModel):
    title: str = Field(min_length=4, max_length=200)
    description: str = Field(min_length=4, max_length=4000)


class ChangelogEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    body: str
    published_at: datetime


class ChangelogEntryWrite(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=1)
    is_published: bool = True


class OrganizationHealthScoreRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    week_of: date
    score: int
    login_score: int
    payment_score: int
    adoption_score: int
    caretaker_score: int
    portal_score: int
    support_score: int
    trend: HealthTrend


class OrganizationHealthSummary(BaseModel):
    organization_id: uuid.UUID
    organization_name: str
    latest_score: int | None
    trend: HealthTrend | None
    week_of: date | None
    is_at_risk: bool


class CustomerSuccessAlertRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    score: int
    triggered_at: datetime
    acknowledged_at: datetime | None
