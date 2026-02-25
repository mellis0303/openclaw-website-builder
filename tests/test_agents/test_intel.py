"""Intel agent tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from src.agents.intel import IntelAgent
from src.models.business import Business, BusinessStatus


@pytest.mark.asyncio
async def test_intel_marks_uncontactable_without_contact(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.intel.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="No Contact Inc",
        status=BusinessStatus.DISCOVERED,
        category="plumber",
        city="Austin",
        state="TX",
    )
    session.add(business)
    await session.commit()

    agent = IntelAgent()
    monkeypatch.setattr(agent.contact_finder, "find_contact", AsyncMock(return_value=None))

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.UNCONTACTABLE


@pytest.mark.asyncio
async def test_intel_stores_site_requirements_note(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.intel.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Apex Plumbing",
        status=BusinessStatus.DISCOVERED,
        category="plumber",
        city="Austin",
        state="TX",
        phone="(512) 555-1212",
    )
    session.add(business)
    await session.commit()

    agent = IntelAgent()
    monkeypatch.setattr(
        agent.contact_finder,
        "find_contact",
        AsyncMock(
            return_value={
                "full_name": "Alex Roe",
                "first_name": "Alex",
                "email": "alex@example.com",
                "phone": "(512) 555-1212",
                "linkedin": "",
            }
        ),
    )
    monkeypatch.setattr(agent, "_find_competitor", AsyncMock(return_value=None))
    monkeypatch.setattr(agent, "_generate_description", AsyncMock(return_value="Great local plumber."))
    monkeypatch.setattr(
        agent,
        "_extract_website_signals",
        AsyncMock(
            return_value={
                "title": "Apex Plumbing",
                "meta_description": "Local plumbing experts",
                "logo_url": "https://example.com/logo.png",
                "cta_phrases": ["Call Now", "Get Estimate"],
                "service_keywords": ["plumbing", "drain", "repair"],
                "trust_elements": ["licensed", "insured"],
            }
        ),
    )
    monkeypatch.setattr(
        agent,
        "_generate_site_requirements",
        AsyncMock(
            return_value={
                "design_direction": "Modern and trustworthy",
                "must_have_sections": ["Services", "Contact", "FAQs", "Reviews"],
                "conversion_priorities": ["Call CTA", "Fast quote form", "Trust badges"],
                "trust_requirements": ["Licensed", "Insured"],
                "brand_keywords": ["professional", "local", "fast"],
                "cta_focus": "Call now",
            }
        ),
    )

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.ENRICHED
        notes = updated.agent_notes or []
        assert any(
            isinstance(note, dict)
            and note.get("agent") == "intel"
            and note.get("type") == "site_requirements"
            and note.get("requirements_json")
            for note in notes
        )
        assert any(
            isinstance(note, dict)
            and note.get("agent") == "intel"
            and note.get("type") == "signal_quality"
            and isinstance(note.get("score"), int)
            for note in notes
        )


def test_intel_extract_domain_normalizes_and_validates() -> None:
    assert IntelAgent._extract_domain("https://www.example.com/path?q=1") == "example.com"
    assert IntelAgent._extract_domain("example.org/contact") == "example.org"
    assert IntelAgent._extract_domain("localhost:3000") is None
    assert IntelAgent._extract_domain("not a url") is None


def test_intel_extract_social_links_filters_and_dedupes() -> None:
    links = IntelAgent._extract_social_links(
        base_url="https://example.com",
        hrefs=[
            "/contact",
            "https://instagram.com/acme",
            "https://www.facebook.com/acme",
            "https://instagram.com/acme",
            "mailto:hello@example.com",
        ],
    )
    assert links == [
        "https://instagram.com/acme",
        "https://www.facebook.com/acme",
    ]
