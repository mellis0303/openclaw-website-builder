"""Business entity and pipeline status machine."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy import (
    Enum as SAEnum,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from src.database import Base
from src.models.types import JSONType


class BusinessStatus(str, enum.Enum):
    DISCOVERED = "discovered"
    ENRICHED = "enriched"
    UNCONTACTABLE = "uncontactable"
    SITE_BUILT = "site_built"
    CONTACTED = "contacted"
    IN_NEGOTIATION = "in_negotiation"
    CLOSED_WON = "closed_won"
    CLOSED_LOST = "closed_lost"
    UNRESPONSIVE = "unresponsive"


class OutreachChannel(str, enum.Enum):
    EMAIL = "email"
    SMS = "sms"
    FACEBOOK = "facebook"
    INSTAGRAM = "instagram"


VALID_TRANSITIONS: dict[BusinessStatus, set[BusinessStatus]] = {
    BusinessStatus.DISCOVERED: {BusinessStatus.ENRICHED, BusinessStatus.UNCONTACTABLE},
    BusinessStatus.ENRICHED: {BusinessStatus.SITE_BUILT, BusinessStatus.CLOSED_LOST},
    BusinessStatus.SITE_BUILT: {BusinessStatus.CONTACTED, BusinessStatus.CLOSED_LOST},
    BusinessStatus.CONTACTED: {
        BusinessStatus.IN_NEGOTIATION,
        BusinessStatus.UNRESPONSIVE,
        BusinessStatus.CLOSED_LOST,
        BusinessStatus.CLOSED_WON,
    },
    BusinessStatus.IN_NEGOTIATION: {
        BusinessStatus.CLOSED_WON,
        BusinessStatus.CLOSED_LOST,
        BusinessStatus.UNRESPONSIVE,
    },
    BusinessStatus.UNRESPONSIVE: {BusinessStatus.IN_NEGOTIATION, BusinessStatus.CLOSED_LOST},
}


class Business(Base):
    __tablename__ = "businesses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    status: Mapped[BusinessStatus] = mapped_column(
        SAEnum(
            BusinessStatus,
            name="business_status",
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        ),
        default=BusinessStatus.DISCOVERED,
        index=True,
        nullable=False,
    )

    # Discovery fields
    business_name: Mapped[str] = mapped_column(String(500), nullable=False)
    category: Mapped[str | None] = mapped_column(String(200), index=True)
    subcategory: Mapped[str | None] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(200), index=True)
    state: Mapped[str | None] = mapped_column(String(100))
    zip_code: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str] = mapped_column(String(100), default="US")
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    phone: Mapped[str | None] = mapped_column(String(50))
    google_maps_url: Mapped[str | None] = mapped_column(Text)
    google_place_id: Mapped[str | None] = mapped_column(String(300), unique=True, index=True)

    # Website assessment
    existing_website_url: Mapped[str | None] = mapped_column(Text)
    has_website: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    website_score: Mapped[int | None] = mapped_column(Integer)
    website_issues: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)

    # Enrichment fields
    owner_name: Mapped[str | None] = mapped_column(String(300))
    owner_first_name: Mapped[str | None] = mapped_column(String(150))
    owner_email: Mapped[str | None] = mapped_column(String(300))
    owner_phone: Mapped[str | None] = mapped_column(String(50))
    owner_linkedin: Mapped[str | None] = mapped_column(Text)
    business_description: Mapped[str | None] = mapped_column(Text)
    photos: Mapped[list[dict[str, str]]] = mapped_column(JSONType, default=list, nullable=False)
    reviews_summary: Mapped[str | None] = mapped_column(Text)
    reviews_positive_themes: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    reviews_negative_themes: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    avg_rating: Mapped[float | None] = mapped_column(Float)
    review_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    operating_hours: Mapped[dict[str, dict[str, str]] | None] = mapped_column(JSONType)
    competitor_with_website: Mapped[str | None] = mapped_column(String(500))
    competitor_website_url: Mapped[str | None] = mapped_column(Text)

    # Demo site
    demo_site_url: Mapped[str | None] = mapped_column(Text)
    demo_site_slug: Mapped[str | None] = mapped_column(String(200))
    demo_site_template: Mapped[str | None] = mapped_column(String(100))
    demo_site_screenshot_url: Mapped[str | None] = mapped_column(Text)
    demo_site_built_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    demo_site_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Outreach
    outreach_channel: Mapped[OutreachChannel | None] = mapped_column(
        SAEnum(
            OutreachChannel,
            name="outreach_channel",
            values_callable=lambda enum_cls: [member.value for member in enum_cls],
        )
    )
    first_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    outreach_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    email_opened: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    email_clicked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Payment
    stripe_customer_id: Mapped[str | None] = mapped_column(String(200))
    stripe_payment_link: Mapped[str | None] = mapped_column(Text)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(200))
    payment_status: Mapped[str | None] = mapped_column(String(50))
    monthly_price: Mapped[float | None] = mapped_column(Float)
    production_domain: Mapped[str | None] = mapped_column(String(500))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Suppression
    do_not_contact: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    do_not_contact_reason: Mapped[str | None] = mapped_column(String(500))

    # Metadata
    agent_notes: Mapped[list[dict[str, str]]] = mapped_column(JSONType, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        Index("idx_businesses_status_created", "status", "created_at"),
        Index("idx_businesses_city_category", "city", "category"),
        Index("idx_businesses_outreach_timing", "status", "last_contacted_at"),
    )

    def can_transition_to(self, new_status: BusinessStatus) -> bool:
        if new_status == self.status:
            return True
        return new_status in VALID_TRANSITIONS.get(self.status, set())

    def transition_to(self, new_status: BusinessStatus) -> None:
        if not self.can_transition_to(new_status):
            allowed = sorted(status.value for status in VALID_TRANSITIONS.get(self.status, set()))
            raise ValueError(
                f"Invalid transition: {self.status.value} -> {new_status.value}. Allowed: {allowed}"
            )
        self.status = new_status
        self.updated_at = datetime.now(UTC)
