"""Website analyzer tests."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import AsyncMock

import httpx
import pytest

from src.services.website_analyzer import WebsiteAnalyzer


@pytest.mark.asyncio
async def test_website_analyzer_unreachable_returns_zero(monkeypatch) -> None:
    analyzer = WebsiteAnalyzer()
    monkeypatch.setattr(analyzer._client, "get", AsyncMock(side_effect=httpx.ConnectError("boom")))

    result = await analyzer.analyze("https://example.com")
    assert result["score"] == 0
    assert "unreachable" in result["issues"]


@pytest.mark.asyncio
async def test_website_analyzer_scores_page(monkeypatch) -> None:
    analyzer = WebsiteAnalyzer()

    response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://example.com"),
        text="<html><meta name='viewport'><a href='mailto:test@example.com'>Email</a><img src='a.jpg'></html>",
        headers={"last-modified": "Wed, 21 Oct 2015 07:28:00 GMT"},
    )
    response._elapsed = timedelta(seconds=1)  # type: ignore[attr-defined]
    monkeypatch.setattr(analyzer._client, "get", AsyncMock(return_value=response))
    monkeypatch.setattr(analyzer, "_llm_quality_check", AsyncMock(return_value=20))

    result = await analyzer.analyze("https://example.com")
    assert result["score"] > 30
