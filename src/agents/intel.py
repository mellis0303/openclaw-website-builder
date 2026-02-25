"""Intel agent: enrich discovered businesses."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx

from src.agents.base import BaseAgent
from src.config import settings
from src.database import AsyncSessionFactory
from src.models.business import Business, BusinessStatus, OutreachChannel
from src.services.contact_finder import ContactFinder
from src.services.google_places import GooglePlacesService
from src.services.llm import LLMService

logger = logging.getLogger(__name__)

TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
META_DESC_RE = re.compile(
    r"""<meta[^>]+name=["']description["'][^>]+content=["']([^"']+)["'][^>]*>""",
    re.IGNORECASE,
)
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
OG_IMAGE_RE = re.compile(
    r"""<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["'][^>]*>""",
    re.IGNORECASE,
)
ICON_LINK_RE = re.compile(
    r"""<link[^>]+rel=["'][^"']*icon[^"']*["'][^>]+href=["']([^"']+)["'][^>]*>""",
    re.IGNORECASE,
)
IMG_TAG_RE = re.compile(r"<img[^>]*>", re.IGNORECASE)
SRC_ATTR_RE = re.compile(r"""src=["']([^"']+)["']""", re.IGNORECASE)
ANCHOR_TEXT_RE = re.compile(r"<a[^>]*>(.*?)</a>", re.IGNORECASE | re.DOTALL)
A_HREF_RE = re.compile(r"""<a[^>]+href=["']([^"']+)["'][^>]*>""", re.IGNORECASE)
BUTTON_TEXT_RE = re.compile(r"<button[^>]*>(.*?)</button>", re.IGNORECASE | re.DOTALL)
HEADING_TEXT_RE = re.compile(r"<h[1-3][^>]*>(.*?)</h[1-3]>", re.IGNORECASE | re.DOTALL)
TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")
STOP_WORDS = {
    "and",
    "the",
    "for",
    "with",
    "your",
    "you",
    "our",
    "are",
    "that",
    "from",
    "this",
    "local",
    "service",
    "services",
}
TRUST_TERMS = [
    "licensed",
    "insured",
    "bonded",
    "certified",
    "family owned",
    "warranty",
    "guarantee",
    "same day",
]
SOCIAL_HOST_MARKERS = {
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "tiktok.com",
    "youtube.com",
    "x.com",
    "twitter.com",
}
GENERIC_EMAIL_LOCALS = {
    "info",
    "support",
    "contact",
    "hello",
    "office",
    "admin",
    "sales",
    "customerservice",
    "team",
    "mail",
}


class IntelAgent(BaseAgent):
    @property
    def agent_name(self) -> str:
        return "intel"

    @property
    def target_status(self) -> Optional[BusinessStatus]:
        return BusinessStatus.DISCOVERED

    @property
    def interval_minutes(self) -> int:
        return settings.INTEL_INTERVAL_MINUTES

    def __init__(self) -> None:
        super().__init__()
        self.contact_finder = ContactFinder()
        self.places_service = GooglePlacesService()
        self._website_client = httpx.AsyncClient(timeout=15, follow_redirects=True)

    async def close(self) -> None:
        await self.contact_finder.aclose()
        await self.places_service.aclose()
        await self._website_client.aclose()
        await super().close()

    async def run_cycle(self) -> None:
        async with AsyncSessionFactory() as session:
            businesses = await self.get_pending_businesses(session, limit=5)
            if not businesses:
                return

            for business in businesses:
                try:
                    await self._enrich_business(session, business)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("[intel] enrichment failed for %s: %s", business.business_name, exc)
                    await self._log_action(
                        "enrichment_failed",
                        status="failure",
                        business_id=business.id,
                        error_message=str(exc),
                        session=session,
                    )
            await session.commit()

    async def _enrich_business(self, session, business: Business) -> None:
        logger.info("[intel] enriching %s", business.business_name)
        notes = list(business.agent_notes or [])

        try:
            await self._refresh_place_details(business)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[intel] place-details refresh skipped for %s: %s",
                business.business_name,
                exc,
            )

        contact = await self.contact_finder.find_contact(
            business_name=business.business_name,
            domain=self._extract_domain(business.existing_website_url),
            city=business.city,
            state=business.state,
            phone=business.phone,
        )
        contact_score = 0
        contact_source = "none"
        contact_confidence = 0.0
        if contact:
            business.owner_name = contact.get("full_name")
            business.owner_first_name = contact.get("first_name")
            business.owner_email = contact.get("email")
            business.owner_phone = contact.get("phone") or business.phone
            business.owner_linkedin = contact.get("linkedin")
            contact_score = int(contact.get("contact_score") or 0)
            contact_source = str(contact.get("source") or "unknown")
            contact_confidence = float(contact.get("confidence") or 0.0)

        business.owner_email = self._normalize_email(business.owner_email)
        has_email = bool(business.owner_email)
        has_phone = bool(business.phone or business.owner_phone)
        email_generic = self._is_generic_email(business.owner_email)

        if not has_email and not has_phone:
            await self.transition_business(
                session,
                business,
                BusinessStatus.UNCONTACTABLE,
                note="No contact data found",
            )
            return

        if has_phone and (not has_email or email_generic):
            business.outreach_channel = OutreachChannel.SMS
        else:
            business.outreach_channel = OutreachChannel.EMAIL

        if business.review_count > 0:
            analysis = await self._analyze_reviews(business)
            business.reviews_summary = str(analysis.get("summary") or "")
            business.reviews_positive_themes = list(analysis.get("positive_themes") or [])
            business.reviews_negative_themes = list(analysis.get("negative_themes") or [])

        competitor = await self._find_competitor(business)
        if competitor:
            business.competitor_with_website = competitor["name"]
            business.competitor_website_url = competitor["website"]

        website_signals = await self._extract_website_signals(business.existing_website_url)
        if website_signals:
            notes.append(
                {
                    "agent": self.agent_name,
                    "type": "website_signals",
                    "at": datetime.now(UTC).isoformat(),
                    "signals": website_signals,
                }
            )
        notes.append(
            {
                "agent": self.agent_name,
                "type": "contact_quality",
                "at": datetime.now(UTC).isoformat(),
                "source": contact_source,
                "contact_score": contact_score,
                "confidence": contact_confidence,
                "has_email": has_email,
                "has_phone": has_phone,
                "generic_email": email_generic,
                "preferred_channel": business.outreach_channel.value,
            }
        )

        business.business_description = await self._generate_description(business)
        site_requirements = await self._generate_site_requirements(
            business=business,
            website_signals=website_signals,
            contact_source=contact_source,
            contact_score=contact_score,
        )
        notes.append(
            {
                "agent": self.agent_name,
                "type": "site_requirements",
                "at": datetime.now(UTC).isoformat(),
                "requirements_json": json.dumps(site_requirements, separators=(",", ":")),
                "requirements": site_requirements,
            }
        )

        signal_score = self._calculate_signal_score(
            business=business,
            has_competitor=bool(competitor),
            requirements=site_requirements,
            website_signals=website_signals,
            contact_score=contact_score,
        )
        business.website_score = signal_score["score"]
        notes.append(
            {
                "agent": self.agent_name,
                "type": "signal_quality",
                "at": datetime.now(UTC).isoformat(),
                **signal_score,
            }
        )
        business.agent_notes = notes

        await self.transition_business(
            session,
            business,
            BusinessStatus.ENRICHED,
            note=(
                f"Enriched email={'yes' if has_email else 'no'} "
                f"phone={'yes' if has_phone else 'no'} competitor={'yes' if competitor else 'no'} "
                f"signal_score={signal_score['score']}"
            ),
        )
        await self.publish_event("openclaw:enriched", str(business.id))

    async def _analyze_reviews(self, business: Business) -> dict[str, object]:
        prompt = f"""Analyze the Google reviews for \"{business.business_name}\", a {business.category}
in {business.city}, {business.state}. They have {business.review_count} reviews
with an average rating of {business.avg_rating}/5.

Generate:
1) 2-sentence summary
2) 3-5 concrete positive themes
3) 1-3 concrete improvement themes

Return JSON:
{{
  "summary": "string",
  "positive_themes": ["string"],
  "negative_themes": ["string"]
}}"""

        try:
            return await LLMService.generate_json(
                prompt=prompt,
                system=(
                    "You summarize local-business reviews with specific, realistic detail. "
                    "Avoid generic filler."
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[intel] review analysis fallback for %s: %s", business.business_name, exc)
            rating = float(business.avg_rating or 0)
            positive = ["Reliable service", "Professional communication", "Good local reputation"]
            negative = ["Inconsistent response times"] if rating and rating < 4.2 else ["Limited online presence"]
            if rating >= 4.5:
                summary = (
                    f"Customers consistently rate {business.business_name} highly for dependable results. "
                    "Most feedback highlights trust and professionalism."
                )
            elif rating >= 3.8:
                summary = (
                    f"{business.business_name} receives generally positive feedback, with strongest comments on quality. "
                    "Some reviews suggest opportunities to improve speed or communication."
                )
            else:
                summary = (
                    f"Reviews for {business.business_name} are mixed, with clear opportunities to improve customer confidence. "
                    "A stronger web experience should address common concerns proactively."
                )
            return {"summary": summary, "positive_themes": positive, "negative_themes": negative}

    async def _find_competitor(self, business: Business) -> Optional[dict[str, str]]:
        if not business.category or not business.city or not business.state:
            return None
        try:
            results = await self.places_service.search_nearby(
                query=f"{business.category} in {business.city}, {business.state}",
                latitude=business.latitude,
                longitude=business.longitude,
                radius=10_000,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[intel] competitor lookup skipped for %s: %s", business.business_name, exc)
            return None
        for result in results:
            if (
                result.get("website")
                and result.get("place_id") != business.google_place_id
                and float(result.get("rating") or 0) >= 3.5
            ):
                return {"name": str(result.get("name")), "website": str(result.get("website"))}
        return None

    async def _generate_description(self, business: Business) -> str:
        prompt = f"""Write a professional 2-3 sentence business description.
Business: {business.business_name}
Category: {business.category}
Location: {business.city}, {business.state}
Rating: {business.avg_rating}/5 ({business.review_count} reviews)
Customer themes: {', '.join(business.reviews_positive_themes or ['quality service'])}

Write in third person. Mention specialty and location. Return plain text only."""

        try:
            return await LLMService.generate(
                prompt=prompt,
                system="Write concise, credible local-business website copy.",
                max_tokens=180,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[intel] description fallback for %s: %s", business.business_name, exc)
            category = business.category or "local service"
            city = business.city or "your area"
            state = business.state or ""
            location = f"{city}, {state}".strip(", ")
            return (
                f"{business.business_name} is a trusted {category} provider serving {location}. "
                f"The team focuses on responsive service, clear communication, and dependable results. "
                "Customers can expect professional support from first contact through project completion."
            )

    async def _generate_site_requirements(
        self,
        business: Business,
        website_signals: Optional[dict[str, object]] = None,
        contact_source: str = "unknown",
        contact_score: int = 0,
    ) -> dict[str, object]:
        signals = website_signals or {}
        prompt = f"""Create a practical website requirements brief for this local business.

Business: {business.business_name}
Category: {business.category}
City/State: {business.city}, {business.state}
Address: {business.address or ''}
Phone: {business.phone or business.owner_phone or ''}
Email: {business.owner_email or ''}
Existing website: {business.existing_website_url or 'none'}
Known website issues: {', '.join(business.website_issues or []) or 'not available'}
Review positives: {', '.join(business.reviews_positive_themes or []) or 'not available'}
Review negatives: {', '.join(business.reviews_negative_themes or []) or 'not available'}
Competitor website: {business.competitor_website_url or 'not available'}
Existing site title: {signals.get('title') or 'not available'}
Existing site meta description: {signals.get('meta_description') or 'not available'}
Existing site CTA phrases: {', '.join(signals.get('cta_phrases') or []) or 'not available'}
Existing site service keywords: {', '.join(signals.get('service_keywords') or []) or 'not available'}
Existing trust elements: {', '.join(signals.get('trust_elements') or []) or 'not available'}
Existing logo URL: {signals.get('logo_url') or 'not available'}
Existing visual color hints: {', '.join(signals.get('color_hints') or []) or 'not available'}
Existing offer terms from site copy: {', '.join(signals.get('offer_terms') or []) or 'not available'}
Existing social links from site: {', '.join(signals.get('social_links') or []) or 'not available'}
Contact signal source: {contact_source}
Contact signal score (0-100): {contact_score}

Return JSON only:
{{
  "design_direction": "string",
  "must_have_sections": ["string"],
  "conversion_priorities": ["string"],
  "trust_requirements": ["string"],
  "brand_keywords": ["string"],
  "cta_focus": "string"
}}
"""

        try:
            raw = await LLMService.generate_json(
                prompt=prompt,
                system=(
                    "You are a senior UX strategist for local-service websites. "
                    "Output concise, implementation-ready requirements."
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[intel] requirements brief fallback for %s: %s",
                business.business_name,
                exc,
            )
            raw = {}

        sections = raw.get("must_have_sections") if isinstance(raw.get("must_have_sections"), list) else []
        sections = [str(item).strip() for item in sections if str(item).strip()][:8]
        if len(sections) < 4:
            sections = [
                "Services overview with clear pricing/estimate path",
                "Trust/social proof block with ratings and real outcomes",
                "Service area and operating hours",
                "Fast contact section with phone-first CTA",
            ]

        priorities = raw.get("conversion_priorities") if isinstance(raw.get("conversion_priorities"), list) else []
        priorities = [str(item).strip() for item in priorities if str(item).strip()][:6]
        if len(priorities) < 3:
            priorities = [
                "Reduce friction to first contact",
                "Highlight credibility above the fold",
                "Make booking/request CTA visible in every major section",
            ]

        trust_requirements = (
            raw.get("trust_requirements") if isinstance(raw.get("trust_requirements"), list) else []
        )
        trust_requirements = [str(item).strip() for item in trust_requirements if str(item).strip()][:6]
        if len(trust_requirements) < 2:
            trust_requirements = ["License/insurance signals", "Review-backed proof points"]

        keywords = raw.get("brand_keywords") if isinstance(raw.get("brand_keywords"), list) else []
        keywords = [str(item).strip() for item in keywords if str(item).strip()][:6]
        if len(keywords) < 3:
            keywords = ["professional", "reliable", "local"]

        return {
            "design_direction": str(raw.get("design_direction") or "Modern local-service professional").strip(),
            "must_have_sections": sections,
            "conversion_priorities": priorities,
            "trust_requirements": trust_requirements,
            "brand_keywords": keywords,
            "cta_focus": str(raw.get("cta_focus") or "Call now for a fast quote").strip(),
        }

    async def _refresh_place_details(self, business: Business) -> None:
        if not business.google_place_id:
            return

        details = await self.places_service.get_place_details(business.google_place_id)
        if not details:
            return

        if details.get("phone") and not business.phone:
            business.phone = str(details["phone"])
        if details.get("website") and not business.existing_website_url:
            business.existing_website_url = str(details["website"])
        if details.get("opening_hours"):
            business.operating_hours = details["opening_hours"]
        if details.get("photos") and not business.photos:
            business.photos = list(details["photos"])

    async def _extract_website_signals(self, url: Optional[str]) -> dict[str, object]:
        if not url:
            return {}

        try:
            response = await self._website_client.get(url)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            logger.info("[intel] website signals skipped for %s: %s", url, exc)
            return {}

        html = response.text
        html_lower = html.lower()
        base_url = str(response.url)

        title_match = TITLE_RE.search(html)
        meta_match = META_DESC_RE.search(html)
        title = self._clean_text(title_match.group(1) if title_match else "")
        meta_description = self._clean_text(meta_match.group(1) if meta_match else "")
        logo_url = self._extract_logo_url(html=html, base_url=base_url)

        cta_texts = [*ANCHOR_TEXT_RE.findall(html), *BUTTON_TEXT_RE.findall(html)]
        cta_phrases = self._dedupe_preserve_order(
            [
                self._clean_text(txt)
                for txt in cta_texts
                if self._looks_like_cta(self._clean_text(txt))
            ]
        )[:8]

        headings = [self._clean_text(txt) for txt in HEADING_TEXT_RE.findall(html)]
        service_keywords = self._extract_service_keywords(
            headings=headings,
            business_name=business_name_from_url_title(url=url, title=title),
        )
        color_hints = self._extract_color_hints(html)
        offer_terms = self._extract_offer_terms(headings + cta_phrases)
        social_links = self._extract_social_links(base_url=base_url, hrefs=A_HREF_RE.findall(html))

        trust_elements = [term for term in TRUST_TERMS if term in html_lower]

        return {
            "title": title,
            "meta_description": meta_description,
            "logo_url": logo_url,
            "cta_phrases": cta_phrases,
            "service_keywords": service_keywords,
            "trust_elements": trust_elements,
            "color_hints": color_hints,
            "offer_terms": offer_terms,
            "social_links": social_links,
        }

    def _calculate_signal_score(
        self,
        business: Business,
        has_competitor: bool,
        requirements: dict[str, object],
        website_signals: dict[str, object],
        contact_score: int = 0,
    ) -> dict[str, object]:
        score = 0
        missing: list[str] = []

        if business.owner_email:
            score += 25
        else:
            missing.append("owner_email")
        if business.phone or business.owner_phone:
            score += 15
        else:
            missing.append("phone")
        if business.business_description:
            score += 10
        else:
            missing.append("business_description")
        if business.reviews_summary:
            score += 10
        else:
            missing.append("reviews_summary")
        if len(business.reviews_positive_themes or []) >= 3:
            score += 10
        else:
            missing.append("positive_review_themes")
        if len(business.photos or []) >= 3:
            score += 8
        else:
            missing.append("photos")
        if business.operating_hours:
            score += 6
        else:
            missing.append("operating_hours")
        if has_competitor:
            score += 5
        else:
            missing.append("competitor_benchmark")
        if website_signals.get("logo_url"):
            score += 5
        else:
            missing.append("logo_signal")
        if len(requirements.get("must_have_sections") or []) >= 4:
            score += 6
        else:
            missing.append("requirements_depth")
        if contact_score >= 70:
            score += 8
        elif contact_score >= 40:
            score += 4
        else:
            missing.append("contact_confidence")
        if len(website_signals.get("color_hints") or []) >= 2:
            score += 4
        else:
            missing.append("brand_color_signal")
        if len(website_signals.get("offer_terms") or []) >= 2:
            score += 4
        else:
            missing.append("offer_signal")
        if len(website_signals.get("social_links") or []) >= 1:
            score += 3
        else:
            missing.append("social_presence_signal")

        grade = "high" if score >= 75 else "medium" if score >= 50 else "low"
        return {"score": min(score, 100), "grade": grade, "missing_signals": missing[:8]}

    @staticmethod
    def _extract_logo_url(html: str, base_url: str) -> str:
        for match in OG_IMAGE_RE.findall(html):
            candidate = urljoin(base_url, match.strip())
            if candidate.startswith(("http://", "https://")):
                return candidate

        for match in ICON_LINK_RE.findall(html):
            candidate = urljoin(base_url, match.strip())
            if candidate.startswith(("http://", "https://")):
                return candidate

        for tag in IMG_TAG_RE.findall(html):
            lowered = tag.lower()
            if "logo" not in lowered and "brand" not in lowered:
                continue
            src_match = SRC_ATTR_RE.search(tag)
            if not src_match:
                continue
            candidate = urljoin(base_url, src_match.group(1).strip())
            if candidate.startswith(("http://", "https://")):
                return candidate
        return ""

    @staticmethod
    def _clean_text(value: str) -> str:
        text = TAG_RE.sub(" ", value)
        text = WHITESPACE_RE.sub(" ", text).strip()
        return text

    @staticmethod
    def _looks_like_cta(text: str) -> bool:
        if len(text) < 4 or len(text) > 70:
            return False
        text_lower = text.lower()
        cta_markers = [
            "call",
            "book",
            "schedule",
            "quote",
            "estimate",
            "contact",
            "get started",
            "learn more",
            "request",
        ]
        return any(marker in text_lower for marker in cta_markers)

    @staticmethod
    def _dedupe_preserve_order(items: list[str]) -> list[str]:
        seen: set[str] = set()
        output: list[str] = []
        for item in items:
            key = item.lower()
            if key in seen:
                continue
            seen.add(key)
            output.append(item)
        return output

    @staticmethod
    def _extract_service_keywords(headings: list[str], business_name: str) -> list[str]:
        tokens: list[str] = []
        banned = {chunk.lower() for chunk in business_name.split() if chunk}
        for heading in headings:
            for raw in re.findall(r"[A-Za-z][A-Za-z&/-]{2,}", heading):
                word = raw.strip().lower()
                if word in STOP_WORDS or word in banned:
                    continue
                if word.isdigit():
                    continue
                tokens.append(word)
        ranked = IntelAgent._dedupe_preserve_order(tokens)
        return ranked[:10]

    @staticmethod
    def _extract_color_hints(html: str) -> list[str]:
        colors: list[str] = []
        for raw in HEX_RE.findall(html):
            value = raw.strip()
            if len(value) == 4:
                value = "#" + "".join(ch * 2 for ch in value[1:])
            if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                colors.append(value.upper())
        return IntelAgent._dedupe_preserve_order(colors)[:5]

    @staticmethod
    def _extract_offer_terms(chunks: list[str]) -> list[str]:
        text = " ".join(chunks).lower()
        offer_markers = [
            "free quote",
            "same day",
            "emergency",
            "financing",
            "discount",
            "warranty",
            "book now",
            "call now",
        ]
        return [marker for marker in offer_markers if marker in text][:5]

    @staticmethod
    def _extract_social_links(base_url: str, hrefs: list[str]) -> list[str]:
        links: list[str] = []
        for href in hrefs:
            candidate = urljoin(base_url, str(href).strip())
            if not candidate.startswith(("http://", "https://")):
                continue
            parsed = urlparse(candidate)
            host = parsed.netloc.lower().replace("www.", "")
            if any(marker in host for marker in SOCIAL_HOST_MARKERS):
                links.append(candidate)
        return IntelAgent._dedupe_preserve_order(links)[:6]

    @staticmethod
    def _extract_domain(url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        candidate = url.strip()
        if not candidate:
            return None
        if "://" not in candidate:
            candidate = f"https://{candidate}"
        parsed = urlparse(candidate)
        netloc = parsed.netloc.lower().replace("www.", "").strip()
        if not netloc:
            return None
        if ":" in netloc:
            netloc = netloc.split(":", 1)[0]
        if "/" in netloc:
            return None
        if "." not in netloc:
            return None
        if not re.fullmatch(r"[a-z0-9.-]+", netloc):
            return None
        return netloc

    @staticmethod
    def _normalize_email(value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        email = str(value).strip().lower()
        if not email or "@" not in email:
            return None
        if len(email) > 320:
            return None
        local, _, domain = email.partition("@")
        if not local or not domain or "." not in domain:
            return None
        if not re.fullmatch(r"[a-z0-9._%+\-]+", local):
            return None
        if not re.fullmatch(r"[a-z0-9.\-]+\.[a-z]{2,}", domain):
            return None
        return email

    @staticmethod
    def _is_generic_email(value: Optional[str]) -> bool:
        if not value or "@" not in value:
            return False
        local = value.split("@", 1)[0].strip().lower()
        return local in GENERIC_EMAIL_LOCALS


def business_name_from_url_title(url: str, title: str) -> str:
    if title:
        return title
    parsed = urlparse(url)
    hostname = parsed.netloc.replace("www.", "")
    return hostname.split(".")[0]


if __name__ == "__main__":
    import asyncio

    asyncio.run(IntelAgent().start())
