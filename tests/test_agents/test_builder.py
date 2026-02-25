"""Builder agent tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from src.agents.builder import BuilderAgent
from src.config import settings
from src.models.business import Business, BusinessStatus
from src.models.demo_site import DemoSite


@pytest.mark.asyncio
async def test_builder_builds_and_transitions(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.builder.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Quick Clean",
        status=BusinessStatus.ENRICHED,
        category="house cleaning",
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
    )
    session.add(business)
    await session.commit()

    agent = BuilderAgent()
    monkeypatch.setattr(
        agent.brand_strategy,
        "generate",
        AsyncMock(
            return_value={
                "brand_voice": "Professional and detail-oriented.",
                "hero_headline": "Sparkling Spaces Every Time",
                "hero_subheadline": "Reliable cleaning services for busy households.",
                "about_summary": "Reliable and detail-oriented cleaners.",
                "primary_cta": "Book Today",
                "secondary_cta": "Request Quote",
                "value_props": ["Fast scheduling", "Trusted team", "Clear pricing"],
                "trust_badges": ["Locally owned", "Insured", "5-star service"],
                "services": [
                    {
                        "title": "Deep Cleaning",
                        "description": "Top-to-bottom clean",
                        "bullets": ["Kitchens", "Bathrooms"],
                    }
                ],
                "process_steps": [
                    {"title": "Consult", "description": "Define the job scope."},
                    {"title": "Clean", "description": "Perform full-service cleaning."},
                    {"title": "Review", "description": "Confirm quality together."},
                ],
                "faqs": [
                    {"question": "Do you bring supplies?", "answer": "Yes, we bring supplies."},
                    {"question": "Are you insured?", "answer": "Yes, fully insured."},
                    {"question": "How do I book?", "answer": "Call us anytime."},
                ],
                "palette": {
                    "primary": "#0F8B63",
                    "secondary": "#075338",
                    "accent": "#66D3A5",
                    "surface": "#FFFFFF",
                    "ink": "#143226",
                },
            }
        ),
    )
    monkeypatch.setattr(
        agent.deployer,
        "deploy",
        AsyncMock(return_value={"url": "https://preview-demo.openclaw.site", "deployment_id": "dep_123"}),
    )
    monkeypatch.setattr(agent.screenshot_service, "capture", AsyncMock(return_value="/tmp/demo.png"))

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.SITE_BUILT
        assert updated.demo_site_url is not None
        assert updated.demo_site_url.startswith(f"{settings.DEMO_SITE_BASE_URL}/demo/")

        demo_result = await check.execute(select(DemoSite).where(DemoSite.business_id == business.id))
        demo_site = demo_result.scalar_one()
        assert "package-card" in demo_site.html_content
        assert "quote-card" in demo_site.html_content
        assert business.business_name in demo_site.html_content


@pytest.mark.asyncio
async def test_builder_rebuilds_dead_pages_links_in_place(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.builder.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Metro Plumbing",
        status=BusinessStatus.CONTACTED,
        category="plumber",
        city="Phoenix",
        state="AZ",
        owner_email="owner@example.com",
        demo_site_slug="metro-plumbing-deadbeef",
        demo_site_url="https://dead-link.openclaw-demos.pages.dev",
    )
    session.add(business)
    await session.commit()

    agent = BuilderAgent()
    monkeypatch.setattr(
        agent.brand_strategy,
        "generate",
        AsyncMock(
            return_value={
                "brand_voice": "Reliable and fast.",
                "hero_headline": "Plumbing Done Right",
                "hero_subheadline": "Local experts for repairs and installs.",
                "about_summary": "Trusted local plumber.",
                "primary_cta": "Call Now",
                "secondary_cta": "Get Estimate",
                "value_props": ["Same-day service", "Licensed techs", "Clear pricing"],
                "trust_badges": ["Licensed", "Insured", "Local"],
                "services": [
                    {
                        "title": "Drain Cleaning",
                        "description": "Fast unclogging service",
                        "bullets": ["Kitchen drains", "Main lines"],
                    }
                ],
                "process_steps": [
                    {"title": "Inspect", "description": "We diagnose the issue."},
                    {"title": "Repair", "description": "We fix it with durable parts."},
                    {"title": "Verify", "description": "We test before leaving."},
                ],
                "faqs": [
                    {"question": "Emergency service?", "answer": "Yes, call anytime."},
                    {"question": "Free estimates?", "answer": "Yes, for most jobs."},
                    {"question": "Service area?", "answer": "Metro area and nearby."},
                ],
                "palette": {
                    "primary": "#0A5E9A",
                    "secondary": "#084570",
                    "accent": "#66B6E8",
                    "surface": "#FFFFFF",
                    "ink": "#123047",
                },
            }
        ),
    )
    monkeypatch.setattr(
        agent.deployer,
        "deploy",
        AsyncMock(return_value={"url": "https://preview-demo.openclaw.site", "deployment_id": "dep_999"}),
    )
    monkeypatch.setattr(agent.screenshot_service, "capture", AsyncMock(return_value="/tmp/demo2.png"))

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.id == business.id))
        updated = result.scalar_one()
        assert updated.status == BusinessStatus.CONTACTED
        assert updated.demo_site_url == f"{settings.DEMO_SITE_BASE_URL}/demo/metro-plumbing-deadbeef"


def test_builder_render_quality_flags_template_tokens() -> None:
    business = Business(
        business_name="Metro Plumbing",
        status=BusinessStatus.ENRICHED,
        city="Austin",
        state="TX",
    )
    html = """
    <html>
      <head><meta name="viewport" content="width=device-width, initial-scale=1.0" /></head>
      <body>
        <section></section><section></section><section></section>
        <a href="tel:+15125550123">Call</a>
        <div class="service"></div>
        <details><summary>Q</summary><p>A</p></details>
        {{ leaked_token }}
      </body>
    </html>
    """
    score, gaps = BuilderAgent._assess_render_quality(html=html, business=business)
    assert "template_tokens_leaked" in gaps
    assert score < 72
