"""Builder agent: generate and deploy premium demo websites."""

from __future__ import annotations

import logging
import re
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import or_, select

from src.agents.base import BaseAgent
from src.config import settings
from src.database import AsyncSessionFactory
from src.models.business import Business, BusinessStatus
from src.models.demo_site import DemoSite
from src.services.brand_strategy import BrandStrategyService
from src.services.screenshot import ScreenshotService
from src.services.site_deployer import SiteDeployer
from src.services.template_engine import TemplateEngine
from src.utils.slugify import slugify

logger = logging.getLogger(__name__)

SECTION_RE = re.compile(r"<section\b", re.IGNORECASE)
SERVICE_CARD_RE = re.compile(r'class="service"', re.IGNORECASE)
PACKAGE_CARD_RE = re.compile(r'class="package-card"', re.IGNORECASE)
QUOTE_CARD_RE = re.compile(r'class="quote-card"', re.IGNORECASE)
DETAILS_RE = re.compile(r"<details\b", re.IGNORECASE)
CTA_LINK_RE = re.compile(r'href="(?:tel:|mailto:|https?://[^"]+)"', re.IGNORECASE)

CATEGORY_STYLE_MAP = {
    "plumber": "home_services",
    "electrician": "home_services",
    "hvac": "home_services",
    "handyman": "home_services",
    "landscaping": "home_services",
    "lawn care": "home_services",
    "tree service": "home_services",
    "fencing": "home_services",
    "roofing": "home_services",
    "painting": "home_services",
    "concrete": "home_services",
    "drywall": "home_services",
    "flooring": "home_services",
    "garage door": "home_services",
    "locksmith": "home_services",
    "appliance repair": "home_services",
    "septic": "home_services",
    "hair salon": "beauty_wellness",
    "barbershop": "beauty_wellness",
    "tattoo": "beauty_wellness",
    "spa": "beauty_wellness",
    "yoga": "beauty_wellness",
    "personal trainer": "beauty_wellness",
    "auto detailing": "automotive",
    "mobile mechanic": "automotive",
    "towing": "automotive",
    "catering": "food_service",
    "food truck": "food_service",
    "bakery": "food_service",
    "photography": "professional",
    "tutoring": "professional",
    "consultant": "professional",
    "dog grooming": "pet_services",
    "pet sitting": "pet_services",
    "house cleaning": "cleaning",
    "carpet cleaning": "cleaning",
    "pressure washing": "cleaning",
    "window cleaning": "cleaning",
    "pool cleaning": "cleaning",
    "junk removal": "cleaning",
    "pest control": "cleaning",
    "moving company": "cleaning",
    "snow removal": "cleaning",
}

STYLE_FONT_MAP = {
    "home_services": ("'Space Grotesk', sans-serif", "'Manrope', sans-serif"),
    "beauty_wellness": ("'Playfair Display', serif", "'Manrope', sans-serif"),
    "automotive": ("'Sora', sans-serif", "'Outfit', sans-serif"),
    "food_service": ("'Fraunces', serif", "'Nunito Sans', sans-serif"),
    "professional": ("'IBM Plex Serif', serif", "'IBM Plex Sans', sans-serif"),
    "pet_services": ("'Baloo 2', cursive", "'Nunito', sans-serif"),
    "cleaning": ("'Barlow Condensed', sans-serif", "'Public Sans', sans-serif"),
    "general": ("'Syne', sans-serif", "'DM Sans', sans-serif"),
}


class BuilderAgent(BaseAgent):
    @property
    def agent_name(self) -> str:
        return "builder"

    @property
    def target_status(self) -> Optional[BusinessStatus]:
        return BusinessStatus.ENRICHED

    @property
    def interval_minutes(self) -> int:
        return settings.BUILDER_INTERVAL_MINUTES

    def __init__(self) -> None:
        super().__init__()
        self.template_engine = TemplateEngine()
        self.deployer = (
            SiteDeployer() if settings.CLOUDFLARE_API_TOKEN and settings.CLOUDFLARE_ACCOUNT_ID else None
        )
        self.screenshot_service = ScreenshotService()
        self.brand_strategy = BrandStrategyService()

    async def close(self) -> None:
        if self.deployer is not None:
            await self.deployer.aclose()
        await self.brand_strategy.aclose()
        await super().close()

    async def run_cycle(self) -> None:
        async with AsyncSessionFactory() as session:
            candidates = await self.get_pending_businesses(session, limit=25)
            businesses = sorted(
                candidates,
                key=self._build_priority_score,
                reverse=True,
            )[:3]
            rebuild_candidates = await self._get_rebuild_candidates(session, limit=10)
            if not businesses and not rebuild_candidates:
                return

            for business in businesses:
                try:
                    await self._build_demo_site(session, business, transition_to_site_built=True)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("[builder] failed for %s: %s", business.business_name, exc)
                    await self._log_action(
                        "build_failed",
                        status="failure",
                        business_id=business.id,
                        error_message=str(exc),
                        session=session,
                    )

            for business in rebuild_candidates:
                try:
                    await self._build_demo_site(session, business, transition_to_site_built=False)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("[builder] rebuild failed for %s: %s", business.business_name, exc)
                    await self._log_action(
                        "rebuild_failed",
                        status="failure",
                        business_id=business.id,
                        error_message=str(exc),
                        session=session,
                    )

            await session.commit()

    def _build_priority_score(self, business: Business) -> float:
        signal_quality = self._extract_note_payload(business, "signal_quality")
        contact_quality = self._extract_note_payload(business, "contact_quality")
        signal_score = float(signal_quality.get("score") or 0)
        contact_score = float(contact_quality.get("contact_score") or 0)
        site_score = float(business.website_score or 0)
        review_count = float(business.review_count or 0)

        score = signal_score * 0.55 + contact_score * 0.35
        score += min(review_count / 5.0, 10.0)
        if business.owner_email:
            score += 6.0
        if business.phone or business.owner_phone:
            score += 4.0
        if site_score and site_score < 40:
            score += 5.0
        return score

    async def _get_rebuild_candidates(self, session, limit: int = 10) -> list[Business]:
        query = (
            select(Business)
            .where(
                Business.status.in_(
                    [
                        BusinessStatus.SITE_BUILT,
                        BusinessStatus.CONTACTED,
                        BusinessStatus.IN_NEGOTIATION,
                        BusinessStatus.CLOSED_WON,
                    ]
                )
            )
            .where(Business.do_not_contact.is_(False))
            .where(
                or_(
                    Business.demo_site_url.is_(None),
                    Business.demo_site_url.ilike("%pages.dev%"),
                )
            )
            .order_by(Business.updated_at.desc())
            .limit(limit)
        )
        result = await session.execute(query)
        return list(result.scalars().all())

    async def _build_demo_site(
        self,
        session,
        business: Business,
        transition_to_site_built: bool = True,
    ) -> None:
        template_name = "premium"
        style_name = self._select_style(business.category)
        heading_font, body_font = STYLE_FONT_MAP.get(style_name, STYLE_FONT_MAP["general"])
        layout_variant = self._select_layout_variant(style_name=style_name, business=business)

        slug = business.demo_site_slug or f"{slugify(business.business_name)}-{str(business.id)[:8]}"
        requirements_hint = self._extract_note_payload(business, "site_requirements", "requirements")
        signal_quality = self._extract_note_payload(business, "signal_quality")
        website_signals = self._extract_note_payload(business, "website_signals", "signals")

        strategy = await self.brand_strategy.generate(business)
        strategy = self._reinforce_strategy_with_intel(
            strategy=strategy,
            business=business,
            requirements_hint=requirements_hint,
            website_signals=website_signals,
        )
        quality_score, quality_gaps = self._assess_strategy_quality(strategy, business)
        if quality_score < settings.BUILDER_MIN_QUALITY_SCORE:
            strategy = self._autofix_strategy_gaps(strategy, business, quality_gaps)
            quality_score, quality_gaps = self._assess_strategy_quality(strategy, business)
        if quality_score < settings.BUILDER_MIN_QUALITY_SCORE and transition_to_site_built:
            notes = list(business.agent_notes or [])
            notes.append(
                {
                    "agent": self.agent_name,
                    "type": "site_quality",
                    "at": datetime.now(UTC).isoformat(),
                    "score": quality_score,
                    "gaps": quality_gaps,
                    "blocked": True,
                    "reason": (
                        f"below_threshold:{quality_score}<{settings.BUILDER_MIN_QUALITY_SCORE}"
                    ),
                    "input_signal_score": signal_quality.get("score"),
                    "input_signal_grade": signal_quality.get("grade"),
                }
            )
            business.agent_notes = notes
            await session.flush()
            await self._log_action(
                action="site_quality_blocked",
                status="failure",
                business_id=business.id,
                details={
                    "score": quality_score,
                    "threshold": settings.BUILDER_MIN_QUALITY_SCORE,
                    "gaps": quality_gaps,
                },
                session=session,
            )
            return

        brand_keywords = self._build_brand_keywords(
            strategy=strategy,
            requirements_hint=requirements_hint,
            website_signals=website_signals,
            business=business,
        )
        service_packages = self._build_service_packages(strategy=strategy, business=business)
        testimonials = self._build_testimonials(strategy=strategy, business=business)
        proof_metrics = self._build_proof_metrics(
            business=business,
            website_signals=website_signals,
        )

        rendered_html = self.template_engine.render(
            template_name=template_name,
            context={
                "business_name": business.business_name,
                "brand_initials": self._business_initials(business.business_name),
                "layout_variant": layout_variant,
                "category": (business.category or "Local Service").title(),
                "hero_headline": strategy["hero_headline"],
                "hero_subheadline": strategy["hero_subheadline"],
                "about_summary": strategy["about_summary"] or (business.business_description or ""),
                "brand_voice": strategy["brand_voice"],
                "brand_keywords": brand_keywords,
                "primary_cta": strategy["primary_cta"],
                "secondary_cta": strategy["secondary_cta"],
                "value_props": strategy["value_props"],
                "trust_badges": strategy["trust_badges"],
                "logo_url": strategy.get("logo_url") or "",
                "requirements_alignment": strategy.get("requirements_alignment") or [],
                "design_direction": str(requirements_hint.get("design_direction") or "").strip(),
                "ideal_customer": strategy.get("ideal_customer")
                or f"Local customers in {business.city or 'your area'}",
                "service_area_copy": strategy.get("service_area_copy")
                or f"Serving {business.city or 'your area'} and nearby communities.",
                "offer_highlights": strategy.get("offer_highlights") or [],
                "service_packages": service_packages,
                "testimonials": testimonials,
                "proof_metrics": proof_metrics,
                "cta_phrases": website_signals.get("cta_phrases") if isinstance(website_signals.get("cta_phrases"), list) else [],
                "trust_elements": website_signals.get("trust_elements") if isinstance(website_signals.get("trust_elements"), list) else [],
                "service_keywords": website_signals.get("service_keywords") if isinstance(website_signals.get("service_keywords"), list) else [],
                "social_links": strategy.get("social_links") or [],
                "services": strategy["services"],
                "process_steps": strategy["process_steps"],
                "faqs": strategy["faqs"],
                "palette": strategy["palette"],
                "font_heading": heading_font,
                "font_body": body_font,
                "style_name": style_name,
                "phone": business.phone or business.owner_phone or "",
                "email": business.owner_email or "",
                "address": business.address or f"{business.city}, {business.state}",
                "city": business.city or "",
                "state": business.state or "",
                "photos": self._normalize_photo_list(business.photos),
                "reviews_summary": business.reviews_summary or "",
                "positive_themes": business.reviews_positive_themes or [],
                "avg_rating": business.avg_rating,
                "review_count": business.review_count,
                "operating_hours": business.operating_hours,
                "google_maps_url": business.google_maps_url or "",
                "canonical_url": business.existing_website_url
                or business.google_maps_url
                or f"https://{settings.BASE_DOMAIN}",
                "year": datetime.now(UTC).year,
            },
        )
        render_quality_score, render_quality_gaps = self._assess_render_quality(
            html=rendered_html,
            business=business,
        )
        if render_quality_score < settings.BUILDER_MIN_RENDER_SCORE and transition_to_site_built:
            notes = list(business.agent_notes or [])
            notes.append(
                {
                    "agent": self.agent_name,
                    "type": "render_quality",
                    "at": datetime.now(UTC).isoformat(),
                    "score": render_quality_score,
                    "gaps": render_quality_gaps,
                    "blocked": True,
                    "reason": (
                        f"below_threshold:{render_quality_score}"
                        f"<{settings.BUILDER_MIN_RENDER_SCORE}"
                    ),
                }
            )
            business.agent_notes = notes
            await session.flush()
            await self._log_action(
                action="render_quality_blocked",
                status="failure",
                business_id=business.id,
                details={
                    "score": render_quality_score,
                    "threshold": settings.BUILDER_MIN_RENDER_SCORE,
                    "gaps": render_quality_gaps,
                },
                session=session,
            )
            return

        deployment_id: str | None = None
        deployed_url: str | None = None
        if self.deployer is not None:
            try:
                with tempfile.TemporaryDirectory(prefix="openclaw-site-") as tmp_dir:
                    site_dir = Path(tmp_dir) / slug
                    site_dir.mkdir(parents=True, exist_ok=True)
                    index_path = site_dir / "index.html"
                    index_path.write_text(rendered_html, encoding="utf-8")
                    deployment = await self.deployer.deploy(source_dir=str(site_dir), site_slug=slug)
                    deployment_id = deployment.get("deployment_id")
                    deployed_url = str(deployment.get("url") or "").strip() or None
                    screenshot_path = await self.screenshot_service.capture(
                        url=index_path.resolve().as_uri(),
                        output_filename=f"{slug}.png",
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[builder] cloudflare deploy failed for %s: %s", business.business_name, exc)
                with tempfile.TemporaryDirectory(prefix="openclaw-site-") as tmp_dir:
                    site_dir = Path(tmp_dir) / slug
                    site_dir.mkdir(parents=True, exist_ok=True)
                    index_path = site_dir / "index.html"
                    index_path.write_text(rendered_html, encoding="utf-8")
                    screenshot_path = await self.screenshot_service.capture(
                        url=index_path.resolve().as_uri(),
                        output_filename=f"{slug}.png",
                    )
        else:
            with tempfile.TemporaryDirectory(prefix="openclaw-site-") as tmp_dir:
                site_dir = Path(tmp_dir) / slug
                site_dir.mkdir(parents=True, exist_ok=True)
                index_path = site_dir / "index.html"
                index_path.write_text(rendered_html, encoding="utf-8")
                screenshot_path = await self.screenshot_service.capture(
                    url=index_path.resolve().as_uri(),
                    output_filename=f"{slug}.png",
                )

        api_demo_url = self._demo_url(slug)
        preview_url = deployed_url or api_demo_url

        business.demo_site_url = api_demo_url
        business.demo_site_slug = slug
        business.demo_site_template = template_name
        business.demo_site_screenshot_url = screenshot_path
        business.demo_site_built_at = datetime.now(UTC)
        business.demo_site_expires_at = datetime.now(UTC) + timedelta(days=settings.DEMO_SITE_TTL_DAYS)

        session.add(
            DemoSite(
                business_id=business.id,
                slug=slug,
                template_name=template_name,
                preview_url=preview_url,
                html_content=rendered_html,
                screenshot_url=screenshot_path,
                deployment_id=deployment_id,
                expires_at=business.demo_site_expires_at,
            )
        )

        if transition_to_site_built:
            await self.transition_business(
                session,
                business,
                BusinessStatus.SITE_BUILT,
                note=f"Premium demo site built: {api_demo_url}",
            )
            await self.publish_event("openclaw:site_built", str(business.id))
        else:
            notes = list(business.agent_notes or [])
            notes.append(
                {
                    "agent": self.agent_name,
                    "note": f"Demo site rebuilt in place: {api_demo_url}",
                    "at": datetime.now(UTC).isoformat(),
                }
            )
            business.agent_notes = notes
            await session.flush()
            await self._log_action(
                action="site_rebuilt",
                status="success",
                business_id=business.id,
                details={
                    "demo_url": api_demo_url,
                    "preview_url": preview_url,
                },
                session=session,
            )

        notes = list(business.agent_notes or [])
        notes.append(
            {
                "agent": self.agent_name,
                "type": "site_quality",
                "at": datetime.now(UTC).isoformat(),
                "score": quality_score,
                "gaps": quality_gaps,
                "input_signal_score": signal_quality.get("score"),
                "input_signal_grade": signal_quality.get("grade"),
            }
        )
        notes.append(
            {
                "agent": self.agent_name,
                "type": "render_quality",
                "at": datetime.now(UTC).isoformat(),
                "score": render_quality_score,
                "gaps": render_quality_gaps,
            }
        )
        business.agent_notes = notes

    @staticmethod
    def _demo_url(slug: str) -> str:
        base_url = settings.DEMO_SITE_BASE_URL.strip().rstrip("/")
        if not base_url:
            raise RuntimeError("DEMO_SITE_BASE_URL is required for demo links")
        return f"{base_url}/demo/{slug}"

    @staticmethod
    def _select_layout_variant(style_name: str, business: Business) -> str:
        variants_by_style = {
            "home_services": ["forge", "angular", "studio"],
            "beauty_wellness": ["editorial", "aurora", "studio"],
            "automotive": ["forge", "mono", "angular"],
            "food_service": ["aurora", "editorial", "studio"],
            "professional": ["mono", "editorial", "studio"],
            "pet_services": ["aurora", "studio", "editorial"],
            "cleaning": ["forge", "studio", "mono"],
            "general": ["studio", "editorial", "angular"],
        }
        variants = variants_by_style.get(style_name, variants_by_style["general"])
        seed = sum(ord(ch) for ch in f"{business.business_name}-{business.id}")
        return variants[seed % len(variants)]

    @staticmethod
    def _build_brand_keywords(
        strategy: dict[str, Any],
        requirements_hint: dict[str, Any],
        website_signals: dict[str, Any],
        business: Business,
    ) -> list[str]:
        keywords = strategy.get("brand_keywords") if isinstance(strategy.get("brand_keywords"), list) else []
        out = [str(item).strip() for item in keywords if str(item).strip()]
        req_keywords = (
            requirements_hint.get("brand_keywords")
            if isinstance(requirements_hint.get("brand_keywords"), list)
            else []
        )
        out.extend(str(item).strip() for item in req_keywords if str(item).strip())

        trust_elements = (
            website_signals.get("trust_elements")
            if isinstance(website_signals.get("trust_elements"), list)
            else []
        )
        out.extend(str(item).replace("_", " ").strip() for item in trust_elements if str(item).strip())

        if business.category:
            out.append(f"{business.category} expertise")
        if business.city:
            out.append(f"{business.city} local")

        deduped = BuilderAgent._dedupe_list(out)
        if len(deduped) < 3:
            deduped.extend(["clear communication", "quality-first execution", "responsive support"])
            deduped = BuilderAgent._dedupe_list(deduped)
        return deduped[:8]

    @staticmethod
    def _build_service_packages(strategy: dict[str, Any], business: Business) -> list[dict[str, Any]]:
        raw_packages = (
            strategy.get("service_packages")
            if isinstance(strategy.get("service_packages"), list)
            else []
        )
        packages: list[dict[str, Any]] = []
        for entry in raw_packages:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            subtitle = str(entry.get("subtitle") or "").strip()
            highlights = entry.get("highlights") if isinstance(entry.get("highlights"), list) else []
            clean_highlights = [str(item).strip() for item in highlights if str(item).strip()][:4]
            if not name:
                continue
            packages.append(
                {
                    "name": name,
                    "subtitle": subtitle or "Tailored around your business goals.",
                    "highlights": clean_highlights
                    or ["Fast response", "Clear deliverables", "Reliable follow-through"],
                }
            )

        services = strategy.get("services") if isinstance(strategy.get("services"), list) else []
        if len(packages) < 2:
            packages = []
            for service in services[:3]:
                if not isinstance(service, dict):
                    continue
                title = str(service.get("title") or "").strip()
                description = str(service.get("description") or "").strip()
                bullets = service.get("bullets") if isinstance(service.get("bullets"), list) else []
                clean_bullets = [str(item).strip() for item in bullets if str(item).strip()][:4]
                if not title:
                    continue
                packages.append(
                    {
                        "name": title,
                        "subtitle": description or "Designed for practical, high-quality outcomes.",
                        "highlights": clean_bullets
                        or ["Defined scope", "Proactive updates", "Quality assurance"],
                    }
                )

        if len(packages) < 2:
            category = (business.category or "service").title()
            packages = [
                {
                    "name": f"{category} Essentials",
                    "subtitle": "Practical support for the highest-priority needs.",
                    "highlights": [
                        "Fast scheduling",
                        "Transparent recommendations",
                        "Reliable baseline delivery",
                    ],
                },
                {
                    "name": f"{category} Complete",
                    "subtitle": "Broader coverage and higher-touch execution for complex needs.",
                    "highlights": [
                        "Expanded service scope",
                        "Priority coordination",
                        "Outcome-focused follow-through",
                    ],
                },
                {
                    "name": "Signature Program",
                    "subtitle": "Premium planning and execution for mission-critical projects.",
                    "highlights": [
                        "Senior-level oversight",
                        "Strategic recommendations",
                        "Post-delivery support",
                    ],
                },
            ]
        return packages[:3]

    @staticmethod
    def _build_testimonials(strategy: dict[str, Any], business: Business) -> list[dict[str, str]]:
        raw_testimonials = (
            strategy.get("testimonials")
            if isinstance(strategy.get("testimonials"), list)
            else []
        )
        testimonials: list[dict[str, str]] = []
        for item in raw_testimonials:
            if not isinstance(item, dict):
                continue
            quote = str(item.get("quote") or "").strip()
            author = str(item.get("author") or "").strip()
            if not quote:
                continue
            testimonials.append(
                {
                    "quote": quote,
                    "author": author or f"{business.city or 'Local'} client",
                }
            )

        if len(testimonials) < 2:
            themes = [str(item).strip() for item in (business.reviews_positive_themes or []) if str(item).strip()]
            for theme in themes[:3]:
                testimonials.append(
                    {
                        "quote": (
                            f"The team delivered {theme.lower()} and made the whole process straightforward."
                        ),
                        "author": f"{business.city or 'Local'} customer",
                    }
                )

        if len(testimonials) < 2:
            testimonials = [
                {
                    "quote": f"{business.business_name} kept communication clear and delivered exactly as promised.",
                    "author": f"{business.city or 'Local'} customer",
                },
                {
                    "quote": "High-quality results, fair recommendations, and no surprises.",
                    "author": "Verified client",
                },
            ]
        return testimonials[:4]

    @staticmethod
    def _build_proof_metrics(
        business: Business,
        website_signals: dict[str, Any],
    ) -> list[dict[str, str]]:
        metrics: list[dict[str, str]] = []
        if business.avg_rating:
            metrics.append({"label": "Average rating", "value": f"{business.avg_rating:.1f}/5"})
        if business.review_count:
            metrics.append({"label": "Customer reviews", "value": str(business.review_count)})
        if business.city:
            metrics.append({"label": "Local focus", "value": business.city})

        trust_elements = (
            website_signals.get("trust_elements")
            if isinstance(website_signals.get("trust_elements"), list)
            else []
        )
        if trust_elements:
            metrics.append(
                {
                    "label": "Trust signals",
                    "value": str(min(len(trust_elements), 6)),
                }
            )
        if business.phone or business.owner_phone:
            metrics.append({"label": "Direct phone access", "value": "Available"})
        if business.owner_email:
            metrics.append({"label": "Email response channel", "value": "Available"})

        if len(metrics) < 3:
            metrics.extend(
                [
                    {"label": "Project approach", "value": "Scope-first"},
                    {"label": "Communication", "value": "Proactive"},
                    {"label": "Service standard", "value": "Quality-first"},
                ]
            )
        return metrics[:6]

    @staticmethod
    def _select_style(category: Optional[str]) -> str:
        if not category:
            return "general"
        category_lower = category.lower()
        for keyword, style in CATEGORY_STYLE_MAP.items():
            if keyword in category_lower:
                return style
        return "general"

    @staticmethod
    def _business_initials(name: str) -> str:
        tokens = [chunk for chunk in name.strip().split() if chunk]
        if not tokens:
            return "OC"
        if len(tokens) == 1:
            return tokens[0][:2].upper()
        return f"{tokens[0][0]}{tokens[1][0]}".upper()

    @staticmethod
    def _extract_note_payload(
        business: Business,
        note_type: str,
        payload_key: str | None = None,
    ) -> dict[str, Any]:
        notes = business.agent_notes if isinstance(business.agent_notes, list) else []
        for note in reversed(notes):
            if not isinstance(note, dict):
                continue
            if str(note.get("agent") or "") != "intel":
                continue
            if str(note.get("type") or "") != note_type:
                continue
            if payload_key:
                payload = note.get(payload_key)
                if isinstance(payload, dict):
                    return payload
                return {}
            return note
        return {}

    @staticmethod
    def _reinforce_strategy_with_intel(
        strategy: dict[str, Any],
        business: Business,
        requirements_hint: dict[str, Any],
        website_signals: dict[str, Any],
    ) -> dict[str, Any]:
        reinforced = dict(strategy)

        hero_subheadline = str(reinforced.get("hero_subheadline") or "").strip()
        city = str(business.city or "").strip()
        state = str(business.state or "").strip()
        if city and city.lower() not in hero_subheadline.lower():
            location = f"{city}, {state}" if state else city
            if hero_subheadline:
                hero_subheadline = f"{hero_subheadline} Serving {location}."
            else:
                hero_subheadline = f"Trusted {business.category or 'local services'} in {location}."
        reinforced["hero_subheadline"] = hero_subheadline

        if not str(reinforced.get("logo_url") or "").startswith(("http://", "https://")):
            logo_signal = str(website_signals.get("logo_url") or "").strip()
            if logo_signal.startswith(("http://", "https://")):
                reinforced["logo_url"] = logo_signal

        requirements_alignment = (
            reinforced.get("requirements_alignment")
            if isinstance(reinforced.get("requirements_alignment"), list)
            else []
        )
        requirements_alignment = [str(item).strip() for item in requirements_alignment if str(item).strip()]
        requirements_alignment.extend(
            [
                str(item).strip()
                for item in (
                    requirements_hint.get("must_have_sections")
                    if isinstance(requirements_hint.get("must_have_sections"), list)
                    else []
                )
                if str(item).strip()
            ]
        )
        requirements_alignment.extend(
            [
                str(item).strip()
                for item in (
                    requirements_hint.get("conversion_priorities")
                    if isinstance(requirements_hint.get("conversion_priorities"), list)
                    else []
                )
                if str(item).strip()
            ]
        )
        reinforced["requirements_alignment"] = BuilderAgent._dedupe_list(requirements_alignment)[:6]

        services = reinforced.get("services") if isinstance(reinforced.get("services"), list) else []
        used_titles = {
            str(entry.get("title") or "").strip().lower()
            for entry in services
            if isinstance(entry, dict)
        }
        service_keywords = (
            website_signals.get("service_keywords")
            if isinstance(website_signals.get("service_keywords"), list)
            else []
        )
        for keyword in service_keywords:
            title = str(keyword).strip().title()
            if not title or title.lower() in used_titles:
                continue
            services.append(
                {
                    "title": title,
                    "description": (
                        f"Reliable {title.lower()} support for "
                        f"{business.city or 'local'} customers."
                    ),
                    "bullets": ["Fast response", "Clear pricing", "Quality workmanship"],
                }
            )
            used_titles.add(title.lower())
            if len(services) >= 5:
                break
        reinforced["services"] = services[:6]

        value_props = reinforced.get("value_props") if isinstance(reinforced.get("value_props"), list) else []
        value_props = [str(item).strip() for item in value_props if str(item).strip()]
        trust_requirements = (
            requirements_hint.get("trust_requirements")
            if isinstance(requirements_hint.get("trust_requirements"), list)
            else []
        )
        value_props.extend(str(item).strip() for item in trust_requirements if str(item).strip())
        reinforced["value_props"] = BuilderAgent._dedupe_list(value_props)[:4]

        faqs = reinforced.get("faqs") if isinstance(reinforced.get("faqs"), list) else []
        if len(faqs) < 3:
            faqs = [
                *faqs,
                {
                    "question": "What areas do you serve?",
                    "answer": (
                        f"We serve {business.city or 'the local area'}"
                        + (f", {business.state}" if business.state else "")
                        + " and nearby neighborhoods."
                    ),
                },
                {
                    "question": "How do I get a quote?",
                    "answer": "Call or message us for a clear quote and next-step timeline.",
                },
            ]
        reinforced["faqs"] = faqs[:5]

        return reinforced

    @staticmethod
    def _dedupe_list(items: list[str]) -> list[str]:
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
    def _normalize_photo_list(raw_photos: object) -> list[dict[str, str]]:
        if not isinstance(raw_photos, list):
            return []
        photos: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in raw_photos:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                continue
            if url in seen:
                continue
            seen.add(url)
            photos.append({"url": url, "attribution": str(item.get("attribution") or "").strip()})
            if len(photos) >= 6:
                break
        return photos

    @staticmethod
    def _assess_render_quality(html: str, business: Business) -> tuple[int, list[str]]:
        score = 0
        gaps: list[str] = []
        html_lower = html.lower()

        if '<meta name="viewport"' in html_lower or "<meta name='viewport'" in html_lower:
            score += 12
        else:
            gaps.append("missing_viewport")

        section_count = len(SECTION_RE.findall(html))
        if section_count >= 6:
            score += 16
        elif section_count >= 4:
            score += 10
            gaps.append("limited_section_depth")
        else:
            gaps.append("insufficient_sections")

        cta_count = len(CTA_LINK_RE.findall(html))
        if cta_count >= 3:
            score += 16
        elif cta_count >= 1:
            score += 10
            gaps.append("limited_cta_links")
        else:
            gaps.append("missing_cta_links")

        service_count = len(SERVICE_CARD_RE.findall(html))
        if service_count >= 3:
            score += 14
        elif service_count >= 1:
            score += 8
            gaps.append("limited_service_cards")
        else:
            gaps.append("missing_service_cards")

        package_count = len(PACKAGE_CARD_RE.findall(html))
        if package_count >= 2:
            score += 8
        elif package_count >= 1:
            score += 4
            gaps.append("limited_package_depth")
        else:
            gaps.append("missing_packages")

        quote_count = len(QUOTE_CARD_RE.findall(html))
        if quote_count >= 2:
            score += 8
        elif quote_count >= 1:
            score += 4
            gaps.append("limited_testimonials")
        else:
            gaps.append("missing_testimonials")

        faq_count = len(DETAILS_RE.findall(html))
        if faq_count >= 3:
            score += 10
        elif faq_count >= 1:
            score += 6
            gaps.append("limited_faq_depth")
        else:
            gaps.append("missing_faq")

        if "application/ld+json" in html_lower and "localbusiness" in html_lower:
            score += 10
        else:
            gaps.append("missing_structured_data")

        if business.business_name and business.business_name.lower() in html_lower:
            score += 8
        else:
            gaps.append("missing_business_identity")

        if "{{" not in html and "{%" not in html:
            score += 14
        else:
            gaps.append("template_tokens_leaked")

        top_gaps = gaps[:8]
        if "template_tokens_leaked" in gaps and "template_tokens_leaked" not in top_gaps:
            if top_gaps:
                top_gaps[-1] = "template_tokens_leaked"
            else:
                top_gaps.append("template_tokens_leaked")

        return min(score, 100), top_gaps

    @staticmethod
    def _autofix_strategy_gaps(
        strategy: dict[str, Any],
        business: Business,
        gaps: list[str],
    ) -> dict[str, Any]:
        fixed = dict(strategy)
        city = business.city or "your area"
        state = business.state or ""
        location = f"{city}, {state}".strip(", ")

        if "missing_hero_headline" in gaps:
            fixed["hero_headline"] = f"{business.business_name} | Trusted {business.category or 'Local Service'}"
        if "missing_hero_subheadline" in gaps or "hero_missing_location_signal" in gaps:
            fixed["hero_subheadline"] = (
                f"Professional {business.category or 'local service'} in {location} with fast response and clear pricing."
            )
        if "thin_value_props" in gaps:
            fixed["value_props"] = [
                "Fast response times and clear communication",
                "Transparent pricing before work starts",
                f"Trusted results across {location}",
                "Professional, reliable service delivery",
            ]
        if "missing_services" in gaps or "limited_services_depth" in gaps:
            category = business.category or "service"
            fixed["services"] = [
                {
                    "title": f"{category.title()} Service",
                    "description": f"Professional {category} support tailored to your specific needs.",
                    "bullets": ["Clear scope", "Quality workmanship", "Fast turnaround"],
                },
                {
                    "title": "Maintenance & Support",
                    "description": "Ongoing support to keep everything working smoothly over time.",
                    "bullets": ["Preventative checks", "Priority scheduling", "Reliable follow-through"],
                },
                {
                    "title": "Urgent Requests",
                    "description": "Responsive help when problems cannot wait.",
                    "bullets": ["Rapid response", "Practical solutions", "Local availability"],
                },
            ]
        if "missing_faq_depth" in gaps:
            fixed["faqs"] = [
                {
                    "question": "How quickly can we get started?",
                    "answer": "Most projects can start within a few business days after confirming scope.",
                },
                {
                    "question": "Do you serve my neighborhood?",
                    "answer": f"Yes, we serve {location} and nearby communities.",
                },
                {
                    "question": "How do I get a quote?",
                    "answer": "Contact us by phone or email and we will provide a clear quote.",
                },
            ]
        if "weak_requirements_alignment" in gaps:
            fixed["requirements_alignment"] = [
                "Lead with credibility and immediate contact path",
                "Show trust and service proof before the ask",
                "Keep booking and quote actions visible in every section",
            ]
        if "missing_offer_highlights" in gaps:
            fixed["offer_highlights"] = [
                "Clear, transparent pricing options",
                "Fast response from first contact",
                "Professional execution with reliable follow-through",
            ]
        if "thin_about_summary" in gaps:
            fixed["about_summary"] = (
                f"{business.business_name} delivers dependable {business.category or 'local services'} in {location}. "
                "The team focuses on quality outcomes, responsive communication, and a smooth customer experience "
                "from first contact through completion."
            )
        if "missing_cta_pair" in gaps:
            fixed["primary_cta"] = str(fixed.get("primary_cta") or "Call Now")
            fixed["secondary_cta"] = str(fixed.get("secondary_cta") or "Get a Quote")

        return fixed

    @staticmethod
    def _assess_strategy_quality(strategy: dict[str, object], business: Business) -> tuple[int, list[str]]:
        score = 0
        gaps: list[str] = []

        hero_headline = str(strategy.get("hero_headline") or "")
        hero_subheadline = str(strategy.get("hero_subheadline") or "")
        if hero_headline:
            score += 10
        else:
            gaps.append("missing_hero_headline")

        if hero_subheadline and (business.city or "").lower() in hero_subheadline.lower():
            score += 12
        elif hero_subheadline:
            score += 8
            gaps.append("hero_missing_location_signal")
        else:
            gaps.append("missing_hero_subheadline")

        value_props = strategy.get("value_props") if isinstance(strategy.get("value_props"), list) else []
        if len(value_props) >= 3:
            score += 12
        else:
            gaps.append("thin_value_props")

        services = strategy.get("services") if isinstance(strategy.get("services"), list) else []
        if len(services) >= 3:
            score += 16
        elif len(services) >= 1:
            score += 8
            gaps.append("limited_services_depth")
        else:
            gaps.append("missing_services")

        faqs = strategy.get("faqs") if isinstance(strategy.get("faqs"), list) else []
        if len(faqs) >= 3:
            score += 10
        else:
            gaps.append("missing_faq_depth")

        requirements_alignment = (
            strategy.get("requirements_alignment")
            if isinstance(strategy.get("requirements_alignment"), list)
            else []
        )
        if len(requirements_alignment) >= 3:
            score += 12
        else:
            gaps.append("weak_requirements_alignment")

        logo_url = str(strategy.get("logo_url") or "")
        if logo_url.startswith(("http://", "https://")):
            score += 6
        else:
            gaps.append("no_logo_signal")

        offer_highlights = (
            strategy.get("offer_highlights") if isinstance(strategy.get("offer_highlights"), list) else []
        )
        if len(offer_highlights) >= 3:
            score += 8
        else:
            gaps.append("missing_offer_highlights")

        about_summary = str(strategy.get("about_summary") or "")
        if len(about_summary) >= 90:
            score += 8
        else:
            gaps.append("thin_about_summary")

        cta_primary = str(strategy.get("primary_cta") or "")
        cta_secondary = str(strategy.get("secondary_cta") or "")
        if cta_primary and cta_secondary:
            score += 8
        else:
            gaps.append("missing_cta_pair")

        return min(score, 100), gaps[:8]


if __name__ == "__main__":
    import asyncio

    asyncio.run(BuilderAgent().start())
