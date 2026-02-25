"""Payments agent tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from src.agents.payments import PaymentsAgent
from src.config import settings
from src.models.business import Business, BusinessStatus


@pytest.mark.asyncio
async def test_payments_successful_payment_updates_business(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.payments.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Apex HVAC",
        status=BusinessStatus.CONTACTED,
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
        demo_site_slug="apex-hvac",
    )
    session.add(business)
    await session.commit()

    agent = PaymentsAgent()
    monkeypatch.setattr(agent.email_sender, "send", AsyncMock(return_value="msg_1"))

    await agent.process_successful_payment(
        business_id=str(business.id),
        stripe_subscription_id="sub_123",
        stripe_customer_id="cus_123",
        stripe_event_id="evt_123",
    )

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.CLOSED_WON
        assert updated.payment_status == "active"
        assert updated.stripe_subscription_id == "sub_123"
        assert updated.production_domain == f"{settings.DEMO_SITE_BASE_URL}/demo/apex-hvac"


@pytest.mark.asyncio
async def test_payments_one_time_checkout_marks_paid_one_time(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.payments.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Blue Salon",
        status=BusinessStatus.CONTACTED,
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
        demo_site_slug="blue-salon",
    )
    session.add(business)
    await session.commit()

    agent = PaymentsAgent()
    monkeypatch.setattr(agent.email_sender, "send", AsyncMock(return_value="msg_1"))

    await agent.process_successful_payment(
        business_id=str(business.id),
        stripe_subscription_id="",
        stripe_customer_id="cus_abc",
        stripe_event_id="evt_abc",
        checkout_mode="payment",
        purchase_type="one_time",
    )

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.CLOSED_WON
        assert updated.payment_status == "paid_one_time"
        assert updated.stripe_customer_id == "cus_abc"


@pytest.mark.asyncio
async def test_payments_prefers_demo_site_url_for_production_domain(
    session_factory, session, monkeypatch
) -> None:
    monkeypatch.setattr("src.agents.payments.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Prime Electric",
        status=BusinessStatus.CONTACTED,
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
        demo_site_slug="prime-electric",
        demo_site_url="https://preview-prime-electric.openclaw-demos.pages.dev",
    )
    session.add(business)
    await session.commit()

    agent = PaymentsAgent()
    monkeypatch.setattr(agent.email_sender, "send", AsyncMock(return_value="msg_1"))

    await agent.process_successful_payment(
        business_id=str(business.id),
        stripe_subscription_id="sub_789",
        stripe_customer_id="cus_789",
        stripe_event_id="evt_789",
    )

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.production_domain == "https://preview-prime-electric.openclaw-demos.pages.dev"
