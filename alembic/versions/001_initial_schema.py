"""Initial schema

Revision ID: 001_initial_schema
Revises:
Create Date: 2026-02-23
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


business_status_enum = postgresql.ENUM(
    "discovered",
    "enriched",
    "uncontactable",
    "site_built",
    "contacted",
    "in_negotiation",
    "closed_won",
    "closed_lost",
    "unresponsive",
    name="business_status",
    create_type=False,
)

outreach_channel_enum = postgresql.ENUM(
    "email",
    "sms",
    "facebook",
    "instagram",
    name="outreach_channel",
    create_type=False,
)
outreach_template_enum = postgresql.ENUM(
    "initial",
    "followup_1",
    "followup_2",
    "followup_final",
    "reply",
    name="outreach_template",
    create_type=False,
)
payment_event_type_enum = postgresql.ENUM(
    "checkout_completed",
    "invoice_payment_failed",
    "subscription_cancelled",
    "subscription_updated",
    name="payment_event_type",
    create_type=False,
)


def upgrade() -> None:
    business_status_enum.create(op.get_bind(), checkfirst=True)
    outreach_channel_enum.create(op.get_bind(), checkfirst=True)
    outreach_template_enum.create(op.get_bind(), checkfirst=True)
    payment_event_type_enum.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "businesses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("status", business_status_enum, nullable=False, server_default="discovered"),
        sa.Column("business_name", sa.String(length=500), nullable=False),
        sa.Column("category", sa.String(length=200)),
        sa.Column("subcategory", sa.String(length=200)),
        sa.Column("address", sa.Text()),
        sa.Column("city", sa.String(length=200)),
        sa.Column("state", sa.String(length=100)),
        sa.Column("zip_code", sa.String(length=20)),
        sa.Column("country", sa.String(length=100), nullable=False, server_default="US"),
        sa.Column("latitude", sa.Float()),
        sa.Column("longitude", sa.Float()),
        sa.Column("phone", sa.String(length=50)),
        sa.Column("google_maps_url", sa.Text()),
        sa.Column("google_place_id", sa.String(length=300), unique=True),
        sa.Column("existing_website_url", sa.Text()),
        sa.Column("has_website", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("website_score", sa.Integer()),
        sa.Column("website_issues", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("owner_name", sa.String(length=300)),
        sa.Column("owner_first_name", sa.String(length=150)),
        sa.Column("owner_email", sa.String(length=300)),
        sa.Column("owner_phone", sa.String(length=50)),
        sa.Column("owner_linkedin", sa.Text()),
        sa.Column("business_description", sa.Text()),
        sa.Column("photos", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reviews_summary", sa.Text()),
        sa.Column("reviews_positive_themes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reviews_negative_themes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("avg_rating", sa.Float()),
        sa.Column("review_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("operating_hours", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column("competitor_with_website", sa.String(length=500)),
        sa.Column("competitor_website_url", sa.Text()),
        sa.Column("demo_site_url", sa.Text()),
        sa.Column("demo_site_slug", sa.String(length=200)),
        sa.Column("demo_site_template", sa.String(length=100)),
        sa.Column("demo_site_screenshot_url", sa.Text()),
        sa.Column("demo_site_built_at", sa.DateTime(timezone=True)),
        sa.Column("demo_site_expires_at", sa.DateTime(timezone=True)),
        sa.Column("outreach_channel", outreach_channel_enum),
        sa.Column("first_contacted_at", sa.DateTime(timezone=True)),
        sa.Column("last_contacted_at", sa.DateTime(timezone=True)),
        sa.Column("outreach_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("email_opened", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("email_clicked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("stripe_customer_id", sa.String(length=200)),
        sa.Column("stripe_payment_link", sa.Text()),
        sa.Column("stripe_subscription_id", sa.String(length=200)),
        sa.Column("payment_status", sa.String(length=50)),
        sa.Column("monthly_price", sa.Float()),
        sa.Column("production_domain", sa.String(length=500)),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("do_not_contact", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("do_not_contact_reason", sa.String(length=500)),
        sa.Column("agent_notes", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_businesses_status", "businesses", ["status"])
    op.create_index("ix_businesses_category", "businesses", ["category"])
    op.create_index("ix_businesses_city", "businesses", ["city"])
    op.create_index("ix_businesses_google_place_id", "businesses", ["google_place_id"], unique=True)
    op.create_index("idx_businesses_status_created", "businesses", ["status", "created_at"])
    op.create_index("idx_businesses_city_category", "businesses", ["city", "category"])
    op.create_index("idx_businesses_outreach_timing", "businesses", ["status", "last_contacted_at"])

    op.create_table(
        "search_targets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("category", sa.String(length=200), nullable=False),
        sa.Column("city", sa.String(length=200), nullable=False),
        sa.Column("state", sa.String(length=100), nullable=False),
        sa.Column("zip_code", sa.String(length=20)),
        sa.Column("latitude", sa.String(length=20)),
        sa.Column("longitude", sa.String(length=20)),
        sa.Column("radius_meters", sa.Integer(), nullable=False, server_default="5000"),
        sa.Column("last_searched_at", sa.DateTime(timezone=True)),
        sa.Column("results_found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("new_leads_found", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("search_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("category", "zip_code", name="uq_category_zip"),
    )
    op.create_index("ix_search_targets_category", "search_targets", ["category"])
    op.create_index("ix_search_targets_last_searched_at", "search_targets", ["last_searched_at"])

    op.create_table(
        "demo_sites",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("slug", sa.String(length=200), nullable=False),
        sa.Column("template_name", sa.String(length=100), nullable=False),
        sa.Column("preview_url", sa.Text(), nullable=False),
        sa.Column("screenshot_url", sa.Text()),
        sa.Column("deployment_id", sa.String(length=200)),
        sa.Column("production_domain", sa.String(length=500)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_demo_sites_business_id", "demo_sites", ["business_id"])
    op.create_index("ix_demo_sites_slug", "demo_sites", ["slug"])
    op.create_index("ix_demo_sites_deployment_id", "demo_sites", ["deployment_id"])

    op.create_table(
        "outreach_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_message_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("template", outreach_template_enum, nullable=False),
        sa.Column("subject", sa.String(length=500)),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("external_message_id", sa.String(length=500)),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_outreach_messages_business_id", "outreach_messages", ["business_id"])
    op.create_index("ix_outreach_messages_external_message_id", "outreach_messages", ["external_message_id"])

    op.create_table(
        "payment_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("business_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", payment_event_type_enum, nullable=False),
        sa.Column("stripe_event_id", sa.String(length=200), nullable=False),
        sa.Column("stripe_customer_id", sa.String(length=200)),
        sa.Column("stripe_subscription_id", sa.String(length=200)),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="processed"),
        sa.Column("error_message", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["business_id"], ["businesses.id"], ondelete="SET NULL"),
    )
    op.create_unique_constraint("uq_payment_events_stripe_event_id", "payment_events", ["stripe_event_id"])
    op.create_index("ix_payment_events_business_id", "payment_events", ["business_id"])
    op.create_index("ix_payment_events_stripe_customer_id", "payment_events", ["stripe_customer_id"])
    op.create_index("ix_payment_events_stripe_subscription_id", "payment_events", ["stripe_subscription_id"])


def downgrade() -> None:
    op.drop_index("ix_payment_events_stripe_subscription_id", table_name="payment_events")
    op.drop_index("ix_payment_events_stripe_customer_id", table_name="payment_events")
    op.drop_index("ix_payment_events_business_id", table_name="payment_events")
    op.drop_constraint("uq_payment_events_stripe_event_id", "payment_events", type_="unique")
    op.drop_table("payment_events")

    op.drop_index("ix_outreach_messages_external_message_id", table_name="outreach_messages")
    op.drop_index("ix_outreach_messages_business_id", table_name="outreach_messages")
    op.drop_table("outreach_messages")

    op.drop_index("ix_demo_sites_deployment_id", table_name="demo_sites")
    op.drop_index("ix_demo_sites_slug", table_name="demo_sites")
    op.drop_index("ix_demo_sites_business_id", table_name="demo_sites")
    op.drop_table("demo_sites")

    op.drop_index("ix_search_targets_last_searched_at", table_name="search_targets")
    op.drop_index("ix_search_targets_category", table_name="search_targets")
    op.drop_table("search_targets")

    op.drop_index("idx_businesses_outreach_timing", table_name="businesses")
    op.drop_index("idx_businesses_city_category", table_name="businesses")
    op.drop_index("idx_businesses_status_created", table_name="businesses")
    op.drop_index("ix_businesses_google_place_id", table_name="businesses")
    op.drop_index("ix_businesses_city", table_name="businesses")
    op.drop_index("ix_businesses_category", table_name="businesses")
    op.drop_index("ix_businesses_status", table_name="businesses")
    op.drop_table("businesses")

    payment_event_type_enum.drop(op.get_bind(), checkfirst=True)
    outreach_template_enum.drop(op.get_bind(), checkfirst=True)
    outreach_channel_enum.drop(op.get_bind(), checkfirst=True)
    business_status_enum.drop(op.get_bind(), checkfirst=True)
