"""Google Maps Places API client."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from src.config import settings

logger = logging.getLogger(__name__)

PLACES_SEARCH_URL = "https://maps.googleapis.com/maps/api/place/textsearch/json"
PLACE_DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"
PLACES_PHOTO_URL = "https://maps.googleapis.com/maps/api/place/photo"


class GooglePlacesService:
    def __init__(self, client: Optional[httpx.AsyncClient] = None):
        self._client = client or httpx.AsyncClient(timeout=30)
        self._owned_client = client is None

    async def aclose(self) -> None:
        if self._owned_client:
            await self._client.aclose()

    async def search_nearby(
        self,
        query: str,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        radius: int = 5000,
        page_token: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        if not settings.GOOGLE_MAPS_API_KEY:
            raise RuntimeError("GOOGLE_MAPS_API_KEY is required for Google Places API calls")

        all_results: list[dict[str, Any]] = []
        params: dict[str, Any] = {
            "query": query,
            "key": settings.GOOGLE_MAPS_API_KEY,
            "type": "establishment",
        }
        if latitude is not None and longitude is not None:
            params["location"] = f"{latitude},{longitude}"
            params["radius"] = radius
        if page_token:
            params["pagetoken"] = page_token

        pages_fetched = 0
        retried_without_location = False
        while pages_fetched < 3:
            response = await self._client.get(PLACES_SEARCH_URL, params=params)
            response.raise_for_status()
            data = response.json()

            status = data.get("status")
            if status == "OVER_QUERY_LIMIT":
                raise RuntimeError("Google Places API quota exceeded")
            if status == "INVALID_REQUEST" and not retried_without_location:
                if "location" in params or "radius" in params:
                    logger.warning("Google Places INVALID_REQUEST. Retrying without location/radius")
                    params.pop("location", None)
                    params.pop("radius", None)
                    retried_without_location = True
                    continue
            if status not in {"OK", "ZERO_RESULTS"}:
                logger.warning("Google Places API status=%s body=%s", status, data)
                break

            for result in data.get("results", []):
                location = result.get("geometry", {}).get("location", {})
                all_results.append(
                    {
                        "place_id": result.get("place_id"),
                        "name": result.get("name", ""),
                        "formatted_address": result.get("formatted_address", ""),
                        "latitude": location.get("lat"),
                        "longitude": location.get("lng"),
                        "rating": result.get("rating"),
                        "user_ratings_total": result.get("user_ratings_total", 0),
                        "types": result.get("types", []),
                        "business_status": result.get("business_status"),
                    }
                )

            next_token = data.get("next_page_token")
            if not next_token:
                break
            pages_fetched += 1
            params = {"pagetoken": next_token, "key": settings.GOOGLE_MAPS_API_KEY}
            await asyncio.sleep(2)

        enriched: list[dict[str, Any]] = []
        for place in all_results:
            place_id = place.get("place_id")
            if place_id:
                try:
                    details = await self.get_place_details(place_id)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Google Places details lookup failed for %s: %s", place_id, exc)
                    details = None
                if details:
                    place.update(details)
            enriched.append(place)

        return enriched

    async def get_place_details(self, place_id: str) -> Optional[dict[str, Any]]:
        if not settings.GOOGLE_MAPS_API_KEY:
            raise RuntimeError("GOOGLE_MAPS_API_KEY is required for Google Places API calls")

        params = {
            "place_id": place_id,
            "key": settings.GOOGLE_MAPS_API_KEY,
            "fields": "formatted_phone_number,website,url,opening_hours,photos,name",
        }

        response = await self._client.get(PLACE_DETAILS_URL, params=params)
        response.raise_for_status()
        data = response.json()
        if data.get("status") != "OK":
            return None

        result = data.get("result", {})
        photos: list[dict[str, str]] = []
        for photo in result.get("photos", [])[:5]:
            photo_ref = photo.get("photo_reference")
            if photo_ref:
                photos.append(
                    {
                        "url": (
                            f"{PLACES_PHOTO_URL}?maxwidth=800"
                            f"&photo_reference={photo_ref}&key={settings.GOOGLE_MAPS_API_KEY}"
                        ),
                        "attribution": (photo.get("html_attributions") or [""])[0],
                    }
                )

        day_names = [
            "sunday",
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
        ]
        hours: dict[str, dict[str, str]] = {}
        for period in result.get("opening_hours", {}).get("periods", []):
            open_data = period.get("open", {})
            close_data = period.get("close", {})
            day = int(open_data.get("day", 0))
            day_name = day_names[day]
            hours[day_name] = {
                "open": str(open_data.get("time", "")),
                "close": str(close_data.get("time", "")),
            }

        return {
            "phone": result.get("formatted_phone_number"),
            "website": result.get("website"),
            "url": result.get("url"),
            "opening_hours": hours or None,
            "photos": photos,
        }
