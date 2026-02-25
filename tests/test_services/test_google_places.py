"""Google Places service tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest

from src.services.google_places import GooglePlacesService


@pytest.mark.asyncio
async def test_google_places_search_nearby_enriches_details(monkeypatch) -> None:
    service = GooglePlacesService()

    search_response = httpx.Response(
        200,
        request=httpx.Request("GET", "https://maps.googleapis.com/maps/api/place/textsearch/json"),
        json={
            "status": "OK",
            "results": [
                {
                    "place_id": "abc",
                    "name": "Business",
                    "formatted_address": "123 Main",
                    "geometry": {"location": {"lat": 1.0, "lng": 2.0}},
                }
            ],
        },
    )
    monkeypatch.setattr(service._client, "get", AsyncMock(return_value=search_response))
    monkeypatch.setattr(service, "get_place_details", AsyncMock(return_value={"website": "https://x.com"}))

    rows = await service.search_nearby(query="plumber in 78701")
    assert rows[0]["place_id"] == "abc"
    assert rows[0]["website"] == "https://x.com"
