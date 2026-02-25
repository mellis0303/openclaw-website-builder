"""Scout agent: lead discovery and qualification."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Optional

from sqlalchemy import select

from src.agents.base import BaseAgent
from src.config import settings
from src.database import AsyncSessionFactory
from src.models.business import Business, BusinessStatus
from src.models.search_target import SearchTarget
from src.services.google_places import GooglePlacesService
from src.services.website_analyzer import WebsiteAnalyzer
from src.utils.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

WEBSITE_QUALITY_THRESHOLD = 40


class ScoutAgent(BaseAgent):
    @property
    def agent_name(self) -> str:
        return "scout"

    @property
    def target_status(self) -> Optional[BusinessStatus]:
        return None

    @property
    def interval_minutes(self) -> int:
        return settings.SCOUT_INTERVAL_MINUTES

    def __init__(self) -> None:
        super().__init__()
        self.places_service = GooglePlacesService()
        self.website_analyzer = WebsiteAnalyzer()
        self.rate_limiter = RateLimiter()

    async def close(self) -> None:
        await self.places_service.aclose()
        await self.website_analyzer.aclose()
        await self.rate_limiter.close()
        await super().close()

    async def run_cycle(self) -> None:
        async with AsyncSessionFactory() as session:
            targets_processed = 0
            total_results = 0
            total_new_leads = 0
            max_targets = max(1, int(settings.SCOUT_TARGETS_PER_CYCLE))

            for _ in range(max_targets):
                target = await self._get_next_search_target(session)
                if not target:
                    break
                if not target.category or (not target.zip_code and not target.city):
                    target.last_searched_at = datetime.now(UTC)
                    target.search_count = (target.search_count or 0) + 1
                    await session.flush()
                    continue

                allowed = await self.rate_limiter.is_allowed(
                    "google_maps_daily",
                    max_requests=settings.GOOGLE_MAPS_DAILY_QUOTA,
                    window_seconds=86_400,
                )
                if not allowed:
                    logger.warning("[scout] google maps daily quota exhausted")
                    break

                query = f"{target.category} in {target.zip_code or f'{target.city}, {target.state}'}"
                logger.info("[scout] searching %s", query)
                try:
                    places = await self.places_service.search_nearby(
                        query=query,
                        latitude=float(target.latitude) if target.latitude else None,
                        longitude=float(target.longitude) if target.longitude else None,
                        radius=target.radius_meters,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[scout] search failed target=%s/%s: %s", target.category, target.zip_code, exc)
                    target.last_searched_at = datetime.now(UTC)
                    target.search_count = (target.search_count or 0) + 1
                    await session.flush()
                    continue

                new_leads = 0
                for place in places:
                    place_id = place.get("place_id")
                    if not place_id:
                        continue

                    existing = await session.execute(
                        select(Business).where(Business.google_place_id == place_id)
                    )
                    if existing.scalar_one_or_none() is not None:
                        continue

                    website_url = place.get("website")
                    has_website = bool(website_url)
                    website_score: int | None = None
                    website_issues: list[str] = []

                    if has_website:
                        assessment = await self.website_analyzer.analyze(str(website_url))
                        website_score = int(assessment["score"])
                        website_issues = list(assessment["issues"])
                        if website_score >= WEBSITE_QUALITY_THRESHOLD:
                            continue

                    business = Business(
                        business_name=str(place.get("name") or "Unknown Business"),
                        category=target.category,
                        address=str(place.get("formatted_address") or ""),
                        city=target.city,
                        state=target.state,
                        zip_code=target.zip_code,
                        latitude=place.get("latitude"),
                        longitude=place.get("longitude"),
                        phone=place.get("phone"),
                        google_maps_url=place.get("url"),
                        google_place_id=place_id,
                        existing_website_url=website_url,
                        has_website=has_website,
                        website_score=website_score,
                        website_issues=website_issues,
                        avg_rating=place.get("rating"),
                        review_count=int(place.get("user_ratings_total") or 0),
                        status=BusinessStatus.DISCOVERED,
                        operating_hours=place.get("opening_hours"),
                        photos=place.get("photos") or [],
                    )
                    session.add(business)
                    new_leads += 1

                target.last_searched_at = datetime.now(UTC)
                target.results_found = len(places)
                target.new_leads_found = (target.new_leads_found or 0) + new_leads
                target.search_count = (target.search_count or 0) + 1
                await session.flush()

                targets_processed += 1
                total_results += len(places)
                total_new_leads += new_leads

            if targets_processed == 0:
                logger.info("[scout] no search target")
                return

            await self._log_action(
                "search_completed",
                status="success",
                details={
                    "targets_processed": targets_processed,
                    "results": total_results,
                    "new_leads": total_new_leads,
                },
                session=session,
            )
            await session.commit()
            logger.info(
                "[scout] targets=%s processed=%s new_leads=%s",
                targets_processed,
                total_results,
                total_new_leads,
            )

    async def _get_next_search_target(self, session) -> Optional[SearchTarget]:
        result = await session.execute(
            select(SearchTarget)
            .order_by(SearchTarget.last_searched_at.asc().nulls_first(), SearchTarget.created_at.asc())
            .limit(1)
        )
        return result.scalar_one_or_none()


if __name__ == "__main__":
    import asyncio

    asyncio.run(ScoutAgent().start())
