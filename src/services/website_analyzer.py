"""Website quality scoring for lead qualification."""

from __future__ import annotations

import logging
import re
from email.utils import parsedate_to_datetime

import httpx

from src.services.llm import LLMService

logger = logging.getLogger(__name__)


class WebsiteAnalyzer:
    def __init__(self, client: httpx.AsyncClient | None = None):
        self._client = client or httpx.AsyncClient(timeout=15, follow_redirects=True)
        self._owned_client = client is None

    async def aclose(self) -> None:
        if self._owned_client:
            await self._client.aclose()

    async def analyze(self, url: str) -> dict[str, object]:
        score = 0
        issues: list[str] = []

        try:
            response = await self._client.get(url)
            response.raise_for_status()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Website fetch failed for %s: %s", url, exc)
            return {"score": 0, "issues": ["unreachable"]}

        html = response.text
        html_lower = html.lower()
        final_url = str(response.url)

        # HTTPS
        if final_url.startswith("https://"):
            score += 10
        else:
            issues.append("no_https")

        # Mobile viewport
        if 'name="viewport"' in html_lower or "name='viewport'" in html_lower:
            score += 15
        else:
            issues.append("not_mobile_responsive")

        # Load time
        if response.elapsed.total_seconds() < 5:
            score += 10
        else:
            issues.append("slow_load_time")

        # Contact info
        has_phone = bool(re.search(r"\+?\d[\d\s().-]{7,}\d", html))
        has_tel_link = "tel:" in html_lower
        has_email = bool(re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", html, re.I))
        has_mailto = "mailto:" in html_lower
        if has_phone or has_tel_link or has_email or has_mailto:
            score += 10
        else:
            issues.append("no_contact_info")

        # Broken image heuristic
        img_tags = re.findall(r"<img[^>]+src=[\"']([^\"']*)[\"']", html, re.IGNORECASE)
        broken = [src for src in img_tags if not src or src.startswith("data:") and len(src) < 64]
        if len(broken) <= 1:
            score += 10
        else:
            issues.append("broken_images")

        # Freshness heuristic
        last_modified = response.headers.get("last-modified")
        if last_modified:
            try:
                modified_date = parsedate_to_datetime(last_modified)
                age_days = (parsedate_to_datetime(response.headers["date"]) - modified_date).days if response.headers.get("date") else 0
                if age_days <= 365:
                    score += 10
                else:
                    score += 5
                    issues.append("stale_content")
            except Exception:
                score += 5
                issues.append("unknown_freshness")
        else:
            score += 5
            issues.append("unknown_freshness")

        # LLM quality score
        try:
            snippet = html[:3000]
            llm_score = await self._llm_quality_check(snippet, final_url)
            score += llm_score
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM quality check failed for %s: %s", final_url, exc)
            score += 15
            issues.append("llm_quality_unavailable")

        return {"score": min(score, 100), "issues": issues}

    async def _llm_quality_check(self, html_snippet: str, url: str) -> int:
        prompt = f"""Analyze this website HTML snippet and rate its quality as a local business website.
Consider: professional design, clear service descriptions, modern appearance, working navigation,
clear call-to-action, and overall trustworthiness.

URL: {url}
HTML (first 3000 chars):
{html_snippet}

Respond with ONLY a JSON object:
{{"score": <integer 0-35>, "assessment": "<one sentence summary>"}}"""

        result = await LLMService.generate_json(
            prompt=prompt,
            system=(
                "You are a strict website quality assessor. "
                "Small-business websites should only score above 25 when genuinely modern and clear."
            ),
            max_tokens=120,
        )
        return max(0, min(35, int(result.get("score", 15))))
