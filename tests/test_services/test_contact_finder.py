"""Contact finder tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from src.services.contact_finder import ContactFinder


@pytest.mark.asyncio
async def test_contact_finder_prefers_hunter(monkeypatch) -> None:
    finder = ContactFinder()
    monkeypatch.setattr(
        finder,
        "_hunter_domain_search",
        AsyncMock(
            return_value={
                "full_name": "Alex Roe",
                "first_name": "Alex",
                "email": "alex@company.com",
                "phone": None,
                "linkedin": "https://linkedin.com/in/alex",
                "source": "hunter_domain",
            }
        ),
    )
    monkeypatch.setattr(
        finder,
        "_apollo_search",
        AsyncMock(
            return_value={
                "full_name": "Pat Doe",
                "first_name": "Pat",
                "email": "info@company.com",
                "phone": "+15125551212",
                "linkedin": None,
                "source": "apollo",
            }
        ),
    )
    monkeypatch.setattr(finder, "_hunter_email_finder", AsyncMock(return_value=None))

    result = await finder.find_contact("Biz", domain="example.com")
    await finder.aclose()

    assert result is not None
    assert result.get("source") == "hunter_domain"
    assert result.get("email") == "alex@company.com"
    assert result.get("contact_score", 0) >= 70
    assert result.get("candidate_count") == 2


@pytest.mark.asyncio
async def test_contact_finder_phone_fallback(monkeypatch) -> None:
    finder = ContactFinder()
    monkeypatch.setattr(finder, "_hunter_domain_search", AsyncMock(return_value=None))
    monkeypatch.setattr(finder, "_apollo_search", AsyncMock(return_value=None))
    monkeypatch.setattr(finder, "_hunter_email_finder", AsyncMock(return_value=None))

    result = await finder.find_contact("Biz", domain="example.com", phone="+15125550000")
    await finder.aclose()

    assert result is not None
    assert result.get("source") == "phone_fallback"
    assert result.get("phone") == "+15125550000"
    assert result.get("contact_score", 0) < 50


@pytest.mark.asyncio
async def test_contact_finder_skips_disabled_providers(monkeypatch) -> None:
    finder = ContactFinder()
    finder._hunter_disabled_until = datetime.now(UTC) + timedelta(minutes=30)
    finder._apollo_disabled_until = datetime.now(UTC) + timedelta(minutes=30)

    hunter_domain = AsyncMock(return_value=None)
    apollo_search = AsyncMock(return_value=None)
    hunter_email = AsyncMock(return_value=None)
    monkeypatch.setattr(finder, "_hunter_domain_search", hunter_domain)
    monkeypatch.setattr(finder, "_apollo_search", apollo_search)
    monkeypatch.setattr(finder, "_hunter_email_finder", hunter_email)

    result = await finder.find_contact("Biz", domain="example.com", phone="+15125550000")
    await finder.aclose()

    assert result is not None
    assert result.get("source") == "phone_fallback"
    hunter_domain.assert_not_called()
    apollo_search.assert_not_called()
    hunter_email.assert_not_called()
