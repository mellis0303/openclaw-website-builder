"""Outreach agent tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from src.agents.outreach import OutreachAgent
from src.config import settings
from src.models.business import Business, BusinessStatus, OutreachChannel


@pytest.mark.asyncio
async def test_outreach_sends_initial_email(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.outreach.AsyncSessionFactory", session_factory)
    monkeypatch.setattr("src.agents.outreach.is_business_hours", lambda **_: True)

    business = Business(
        business_name="Metro Plumbing",
        status=BusinessStatus.SITE_BUILT,
        category="plumber",
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
        owner_first_name="Alex",
        outreach_channel=OutreachChannel.EMAIL,
        demo_site_url="https://preview.openclaw.site",
    )
    session.add(business)
    await session.commit()

    agent = OutreachAgent()
    monkeypatch.setattr(agent.rate_limiter, "is_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(agent, "_has_live_demo", AsyncMock(return_value=True))
    monkeypatch.setattr(agent, "publish_event", AsyncMock(return_value=None))
    monkeypatch.setattr(
        agent.stripe_client,
        "create_payment_link",
        AsyncMock(return_value="https://buy.stripe.com/test"),
    )
    monkeypatch.setattr(
        agent,
        "_generate_email",
        AsyncMock(return_value={"subject": "Test", "body": "Body", "html_body": "<p>Body</p>"}),
    )
    monkeypatch.setattr(agent.email_sender, "send", AsyncMock(return_value="msg_123"))

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.CONTACTED
        assert updated.outreach_count == 1
        assert updated.stripe_payment_link == "https://buy.stripe.com/test"


@pytest.mark.asyncio
async def test_outreach_stores_one_time_payment_option_note(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.outreach.AsyncSessionFactory", session_factory)
    monkeypatch.setattr("src.agents.outreach.is_business_hours", lambda **_: True)
    settings.STRIPE_ONE_TIME_PRICE_ID = "price_onetime"

    business = Business(
        business_name="Peak Roofing",
        status=BusinessStatus.SITE_BUILT,
        category="roofing contractor",
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
        owner_first_name="Taylor",
        outreach_channel=OutreachChannel.EMAIL,
        demo_site_url="https://preview.openclaw.site",
        demo_site_slug="peak-roofing",
    )
    session.add(business)
    await session.commit()

    agent = OutreachAgent()
    monkeypatch.setattr(agent.rate_limiter, "is_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(agent, "_has_live_demo", AsyncMock(return_value=True))
    monkeypatch.setattr(agent, "publish_event", AsyncMock(return_value=None))
    monkeypatch.setattr(
        agent.stripe_client,
        "create_payment_link",
        AsyncMock(return_value="https://buy.stripe.com/monthly"),
    )
    monkeypatch.setattr(
        agent.stripe_client,
        "create_one_time_payment_link",
        AsyncMock(return_value="https://buy.stripe.com/onetime"),
    )
    monkeypatch.setattr(
        agent,
        "_generate_email",
        AsyncMock(return_value={"subject": "Test", "body": "Body", "html_body": "<p>Body</p>"}),
    )
    monkeypatch.setattr(agent.email_sender, "send", AsyncMock(return_value="msg_123"))

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.CONTACTED
        notes = updated.agent_notes or []
        payment_notes = [
            note
            for note in notes
            if isinstance(note, dict)
            and note.get("agent") == "outreach"
            and note.get("type") == "payment_options"
        ]
        assert payment_notes, notes
        assert payment_notes[-1].get("monthly_url") == "https://buy.stripe.com/monthly"
        assert payment_notes[-1].get("one_time_url") == "https://buy.stripe.com/onetime"
        assert updated.demo_site_url == f"{settings.DEMO_SITE_BASE_URL}/demo/peak-roofing"
