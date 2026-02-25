"""Scout agent behavior tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from src.agents.scout import ScoutAgent
from src.models.business import Business, BusinessStatus
from src.models.search_target import SearchTarget


@pytest.mark.asyncio
async def test_scout_deduplicates_by_google_place_id(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.scout.AsyncSessionFactory", session_factory)

    target = SearchTarget(category="plumber", city="Austin", state="TX", zip_code="78701")
    existing = Business(
        business_name="Existing",
        google_place_id="place-1",
        status=BusinessStatus.DISCOVERED,
    )
    session.add_all([target, existing])
    await session.commit()

    agent = ScoutAgent()
    monkeypatch.setattr(agent.rate_limiter, "is_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(
        agent.places_service,
        "search_nearby",
        AsyncMock(return_value=[{"place_id": "place-1", "name": "Existing"}]),
    )

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.google_place_id == "place-1"))
        assert len(list(result.scalars().all())) == 1


@pytest.mark.asyncio
async def test_scout_skips_good_website_scores(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.scout.AsyncSessionFactory", session_factory)

    session.add(SearchTarget(category="plumber", city="Austin", state="TX", zip_code="78701"))
    await session.commit()

    agent = ScoutAgent()
    monkeypatch.setattr(agent.rate_limiter, "is_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(
        agent.places_service,
        "search_nearby",
        AsyncMock(
            return_value=[
                {
                    "place_id": "place-2",
                    "name": "Good Site Co",
                    "website": "https://example.com",
                }
            ]
        ),
    )
    monkeypatch.setattr(agent.website_analyzer, "analyze", AsyncMock(return_value={"score": 90, "issues": []}))

    await agent.run_cycle()

    async with session_factory() as check:
        result = await check.execute(select(Business).where(Business.google_place_id == "place-2"))
        assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_scout_stops_when_rate_limited(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.agents.scout.AsyncSessionFactory", session_factory)

    session.add(SearchTarget(category="plumber", city="Austin", state="TX", zip_code="78701"))
    await session.commit()

    agent = ScoutAgent()
    monkeypatch.setattr(agent.rate_limiter, "is_allowed", AsyncMock(return_value=False))
    search_mock = AsyncMock(return_value=[])
    monkeypatch.setattr(agent.places_service, "search_nearby", search_mock)

    await agent.run_cycle()
    search_mock.assert_not_called()
