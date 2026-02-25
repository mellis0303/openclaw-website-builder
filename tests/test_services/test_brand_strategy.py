"""Brand strategy synthesis tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.models.business import Business, BusinessStatus
from src.services.brand_strategy import BrandStrategyService
from src.services.llm import LLMService


@pytest.mark.asyncio
async def test_brand_strategy_uses_intel_notes_for_logo_and_requirements(monkeypatch) -> None:
    business = Business(
        business_name="Apex Plumbing",
        status=BusinessStatus.ENRICHED,
        category="plumber",
        city="Austin",
        state="TX",
        agent_notes=[
            {
                "agent": "intel",
                "type": "site_requirements",
                "requirements": {
                    "must_have_sections": ["Services", "Contact", "Reviews", "FAQ"],
                    "conversion_priorities": [
                        "Call CTA in hero",
                        "Visible trust badges",
                        "Fast estimate flow",
                    ],
                },
            },
            {
                "agent": "intel",
                "type": "website_signals",
                "signals": {
                    "logo_url": "https://example.com/logo.png",
                    "cta_phrases": ["Call Now", "Get Estimate"],
                    "service_keywords": ["plumbing", "repair"],
                },
            },
        ],
    )

    service = BrandStrategyService()
    monkeypatch.setattr(
        service,
        "_extract_website_brand_intel",
        AsyncMock(return_value={"palette": [], "logo_url": ""}),
    )
    monkeypatch.setattr(LLMService, "generate_json", AsyncMock(return_value={}))

    result = await service.generate(business)
    await service.aclose()

    assert result["logo_url"] == "https://example.com/logo.png"
    assert len(result["requirements_alignment"]) >= 3
