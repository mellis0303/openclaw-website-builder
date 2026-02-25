"""Brand and content strategy generation for premium demo sites."""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import urljoin

import httpx

from src.services.llm import LLMService

if TYPE_CHECKING:
    from src.models.business import Business

logger = logging.getLogger(__name__)

HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
RGB_RE = re.compile(
    r"rgba?\(\s*([01]?\d?\d|2[0-4]\d|25[0-5])\s*,\s*"
    r"([01]?\d?\d|2[0-4]\d|25[0-5])\s*,\s*"
    r"([01]?\d?\d|2[0-4]\d|25[0-5])(?:\s*,\s*[\d.]+)?\s*\)"
)
CSS_LINK_RE = re.compile(
    r"""<link[^>]+rel=["']?stylesheet["']?[^>]+href=["']([^"']+)["'][^>]*>""",
    re.IGNORECASE,
)
OG_IMAGE_RE = re.compile(
    r"""<meta[^>]+property=["']og:image["'][^>]+content=["']([^"']+)["'][^>]*>""",
    re.IGNORECASE,
)
ICON_LINK_RE = re.compile(
    r"""<link[^>]+rel=["'][^"']*icon[^"']*["'][^>]+href=["']([^"']+)["'][^>]*>""",
    re.IGNORECASE,
)
IMG_TAG_RE = re.compile(r"""<img[^>]*>""", re.IGNORECASE)
SRC_ATTR_RE = re.compile(r"""src=["']([^"']+)["']""", re.IGNORECASE)

FALLBACK_PALETTE = {
    "primary": "#1E4DD8",
    "secondary": "#102C86",
    "accent": "#FF8A4C",
    "surface": "#FFFFFF",
    "ink": "#111827",
}


def _expand_hex(value: str) -> str:
    value = value.strip().lower()
    if not value.startswith("#"):
        return value
    if len(value) == 4:
        return "#" + "".join(ch * 2 for ch in value[1:])
    if len(value) >= 7:
        return value[:7]
    return value


def _rgb_to_hex(r: str, g: str, b: str) -> str:
    return f"#{int(r):02x}{int(g):02x}{int(b):02x}"


def _luma(hex_color: str) -> float:
    h = _expand_hex(hex_color).lstrip("#")
    if len(h) != 6:
        return 0.0
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _is_neutral(hex_color: str) -> bool:
    h = _expand_hex(hex_color).lstrip("#")
    if len(h) != 6:
        return True
    r = int(h[0:2], 16)
    g = int(h[2:4], 16)
    b = int(h[4:6], 16)
    spread = max(r, g, b) - min(r, g, b)
    return spread < 18


def _valid_hex(value: Any) -> str:
    text = str(value or "").strip()
    if not text.startswith("#"):
        return ""
    expanded = _expand_hex(text)
    if re.fullmatch(r"#[0-9a-f]{6}", expanded):
        return expanded.upper()
    return ""


class BrandStrategyService:
    def __init__(self, client: Optional[httpx.AsyncClient] = None) -> None:
        self._client = client or httpx.AsyncClient(timeout=15, follow_redirects=True)
        self._owned_client = client is None

    async def aclose(self) -> None:
        if self._owned_client:
            await self._client.aclose()

    async def generate(self, business: "Business") -> dict[str, Any]:
        note_signals = self._extract_website_signals_from_notes(business)
        website_intel = await self._extract_website_brand_intel(business.existing_website_url)
        website_palette = website_intel.get("palette", [])
        logo_hint_url = str(note_signals.get("logo_url") or website_intel.get("logo_url") or "")
        requirements_hint = self._extract_requirements_from_notes(business)
        palette_hint = ", ".join(website_palette) if website_palette else "none available"
        requirements_json = json.dumps(requirements_hint, ensure_ascii=True)
        website_signals_json = json.dumps(note_signals, ensure_ascii=True)
        base_description = business.business_description or f"{business.category} in {business.city}, {business.state}"

        prompt = f"""Create a premium local-business website strategy and content plan.

Business: {business.business_name}
Category: {business.category}
Location: {business.city}, {business.state}
Address: {business.address or ''}
Phone: {business.phone or business.owner_phone or ''}
Email: {business.owner_email or ''}
Description: {base_description}
Average rating: {business.avg_rating or 'N/A'}
Review count: {business.review_count or 0}
Positive themes: {', '.join(business.reviews_positive_themes or []) or 'not available'}
Negative themes to proactively address: {', '.join(business.reviews_negative_themes or []) or 'not available'}
Competitor with website: {business.competitor_with_website or 'unknown'}
Website-derived color hints: {palette_hint}
Website-derived logo hint: {logo_hint_url or 'none'}
Structured business requirements brief: {requirements_json}
Website intelligence signals: {website_signals_json}

Requirements:
- Generate a polished, trustworthy, conversion-focused site strategy for mobile and desktop.
- Keep copy specific to this business and city.
- Service descriptions should be concrete and outcome-oriented.
- FAQ answers should reduce buying friction.
- Use clear CTAs and trust signals.

Return valid JSON only:
{{
  "brand_voice": "string",
  "brand_keywords": ["string"],
  "hero_headline": "string",
  "hero_subheadline": "string",
  "about_summary": "string",
  "primary_cta": "string",
  "secondary_cta": "string",
  "value_props": ["string"],
  "trust_badges": ["string"],
  "services": [
    {{"title":"string","description":"string","bullets":["string"]}}
  ],
  "process_steps": [
    {{"title":"string","description":"string"}}
  ],
  "faqs": [
    {{"question":"string","answer":"string"}}
  ],
  "palette": {{
    "primary":"#RRGGBB",
    "secondary":"#RRGGBB",
    "accent":"#RRGGBB",
    "surface":"#RRGGBB",
    "ink":"#RRGGBB"
  }},
  "logo_url": "string",
  "requirements_alignment": ["string"],
  "ideal_customer": "string",
  "service_area_copy": "string",
  "offer_highlights": ["string"],
  "service_packages": [
    {{"name":"string","subtitle":"string","highlights":["string"]}}
  ],
  "testimonials": [
    {{"quote":"string","author":"string"}}
  ],
  "social_links": ["string"]
}}
"""

        try:
            raw = await LLMService.generate_json(
                prompt=prompt,
                system=(
                    "You are a senior conversion copywriter and brand designer for local-business websites. "
                    "Output practical, polished content without fluff."
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Brand strategy fallback for %s: %s", business.business_name, exc)
            raw = self._fallback_from_intel(
                business=business,
                requirements_hint=requirements_hint,
                note_signals=note_signals,
            )
        if not raw:
            raw = self._fallback_from_intel(
                business=business,
                requirements_hint=requirements_hint,
                note_signals=note_signals,
            )
        normalized = self._normalize(raw, business, website_intel, requirements_hint, note_signals)
        return self._reinforce_with_intel(normalized, business, requirements_hint, note_signals)

    def _extract_requirements_from_notes(self, business: "Business") -> dict[str, Any]:
        notes = business.agent_notes if isinstance(business.agent_notes, list) else []
        for note in reversed(notes):
            if not isinstance(note, dict):
                continue
            if str(note.get("agent") or "") != "intel":
                continue
            if str(note.get("type") or "") != "site_requirements":
                continue
            direct = note.get("requirements")
            if isinstance(direct, dict):
                return direct
            raw = str(note.get("requirements_json") or "").strip()
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(parsed, dict):
                return parsed
        return {}

    def _extract_website_signals_from_notes(self, business: "Business") -> dict[str, Any]:
        notes = business.agent_notes if isinstance(business.agent_notes, list) else []
        for note in reversed(notes):
            if not isinstance(note, dict):
                continue
            if str(note.get("agent") or "") != "intel":
                continue
            if str(note.get("type") or "") != "website_signals":
                continue
            signals = note.get("signals")
            if isinstance(signals, dict):
                return signals
        return {}

    async def _extract_website_brand_intel(self, url: Optional[str]) -> dict[str, Any]:
        if not url:
            return {"palette": [], "logo_url": ""}

        try:
            response = await self._client.get(url)
            response.raise_for_status()
        except Exception as exc:  # noqa: BLE001
            logger.info("Brand palette fetch skipped for %s: %s", url, exc)
            return {"palette": [], "logo_url": ""}

        html = response.text
        css_snippets: list[str] = [html]

        stylesheets = CSS_LINK_RE.findall(html)
        for href in stylesheets[:3]:
            absolute = urljoin(str(response.url), href)
            try:
                css_resp = await self._client.get(absolute)
                css_resp.raise_for_status()
                css_snippets.append(css_resp.text)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Stylesheet fetch failed %s: %s", absolute, exc)

        counts: Counter[str] = Counter()
        for snippet in css_snippets:
            for hex_color in HEX_RE.findall(snippet):
                normalized = _expand_hex(hex_color)
                if re.fullmatch(r"#[0-9a-f]{6}", normalized):
                    counts[normalized.upper()] += 1
            for r, g, b in RGB_RE.findall(snippet):
                counts[_rgb_to_hex(r, g, b).upper()] += 1

        palette: list[str] = []
        if counts:
            colorful = [color for color, _ in counts.most_common(20) if not _is_neutral(color)]
            if not colorful:
                colorful = [color for color, _ in counts.most_common(5)]
            palette = colorful[:5]

        logo_url = self._extract_logo_url(html=html, base_url=str(response.url))
        return {"palette": palette, "logo_url": logo_url}

    def _extract_logo_url(self, html: str, base_url: str) -> str:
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

    def _normalize(
        self,
        raw: dict[str, Any],
        business: "Business",
        website_intel: dict[str, Any],
        requirements_hint: dict[str, Any],
        note_signals: dict[str, Any],
    ) -> dict[str, Any]:
        palette_hint = website_intel.get("palette", []) if isinstance(website_intel, dict) else []
        if not isinstance(palette_hint, list):
            palette_hint = []
        note_palette = note_signals.get("color_hints") if isinstance(note_signals.get("color_hints"), list) else []
        palette_candidates = [str(item).strip() for item in [*palette_hint, *note_palette] if str(item).strip()]
        palette_raw = raw.get("palette") if isinstance(raw.get("palette"), dict) else {}
        palette = {
            "primary": _valid_hex(palette_raw.get("primary")) or (palette_candidates[0] if palette_candidates else ""),
            "secondary": _valid_hex(palette_raw.get("secondary"))
            or (palette_candidates[1] if len(palette_candidates) > 1 else ""),
            "accent": _valid_hex(palette_raw.get("accent"))
            or (palette_candidates[2] if len(palette_candidates) > 2 else ""),
            "surface": _valid_hex(palette_raw.get("surface")) or FALLBACK_PALETTE["surface"],
            "ink": _valid_hex(palette_raw.get("ink")) or FALLBACK_PALETTE["ink"],
        }

        if not palette["primary"]:
            palette["primary"] = FALLBACK_PALETTE["primary"]
        if not palette["secondary"]:
            palette["secondary"] = FALLBACK_PALETTE["secondary"]
        if not palette["accent"]:
            palette["accent"] = FALLBACK_PALETTE["accent"]

        # Keep text readable if model emits very light foreground colors.
        if _luma(palette["ink"]) > 190:
            palette["ink"] = FALLBACK_PALETTE["ink"]

        value_props = raw.get("value_props") if isinstance(raw.get("value_props"), list) else []
        value_props = [str(item).strip() for item in value_props if str(item).strip()][:4]
        if len(value_props) < 3:
            value_props = [
                "Fast response and clear communication",
                "Transparent pricing with no surprises",
                f"Trusted by customers across {business.city or 'your area'}",
            ]

        trust_badges = raw.get("trust_badges") if isinstance(raw.get("trust_badges"), list) else []
        trust_badges = [str(item).strip() for item in trust_badges if str(item).strip()][:6]
        if len(trust_badges) < 3:
            trust_badges = [
                "Locally owned and operated",
                "Licensed and insured",
                "5-star customer focus",
            ]

        services_raw = raw.get("services") if isinstance(raw.get("services"), list) else []
        services: list[dict[str, Any]] = []
        for entry in services_raw:
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title") or "").strip()
            description = str(entry.get("description") or "").strip()
            bullets = entry.get("bullets") if isinstance(entry.get("bullets"), list) else []
            clean_bullets = [str(item).strip() for item in bullets if str(item).strip()][:3]
            if title and description:
                services.append(
                    {
                        "title": title,
                        "description": description,
                        "bullets": clean_bullets or ["Customized to your goals", "Reliable delivery"],
                    }
                )
        if not services:
            services = [
                {
                    "title": "Core Service",
                    "description": f"Professional {business.category or 'service'} tailored for local customers.",
                    "bullets": ["Fast turnaround", "Quality workmanship"],
                }
            ]
        services = services[:6]

        process_steps_raw = raw.get("process_steps") if isinstance(raw.get("process_steps"), list) else []
        process_steps: list[dict[str, str]] = []
        for entry in process_steps_raw:
            if not isinstance(entry, dict):
                continue
            title = str(entry.get("title") or "").strip()
            description = str(entry.get("description") or "").strip()
            if title and description:
                process_steps.append({"title": title, "description": description})
        if len(process_steps) < 3:
            process_steps = [
                {"title": "Quick Discovery", "description": "We learn your needs and confirm scope."},
                {"title": "Professional Delivery", "description": "Work is completed to a high standard."},
                {"title": "Ongoing Support", "description": "You get updates and responsive follow-through."},
            ]

        faqs_raw = raw.get("faqs") if isinstance(raw.get("faqs"), list) else []
        faqs: list[dict[str, str]] = []
        for entry in faqs_raw:
            if not isinstance(entry, dict):
                continue
            question = str(entry.get("question") or "").strip()
            answer = str(entry.get("answer") or "").strip()
            if question and answer:
                faqs.append({"question": question, "answer": answer})
        if len(faqs) < 3:
            faqs = [
                {
                    "question": "How quickly can you get started?",
                    "answer": "Most projects can start within a few business days after scoping.",
                },
                {
                    "question": "Do you serve my neighborhood?",
                    "answer": f"Yes, we serve {business.city or 'the local area'} and nearby communities.",
                },
                {
                    "question": "How do I get a quote?",
                    "answer": "Call or message us and we will provide a clear, itemized quote.",
                },
            ]

        requirements_alignment = (
            raw.get("requirements_alignment")
            if isinstance(raw.get("requirements_alignment"), list)
            else []
        )
        requirements_alignment = [
            str(item).strip() for item in requirements_alignment if str(item).strip()
        ][:6]
        if len(requirements_alignment) < 3:
            must_haves = (
                requirements_hint.get("must_have_sections")
                if isinstance(requirements_hint.get("must_have_sections"), list)
                else []
            )
            priorities = (
                requirements_hint.get("conversion_priorities")
                if isinstance(requirements_hint.get("conversion_priorities"), list)
                else []
            )
            requirements_alignment = [
                *[str(item).strip() for item in must_haves if str(item).strip()],
                *[str(item).strip() for item in priorities if str(item).strip()],
            ][:6]
        if len(requirements_alignment) < 3:
            requirements_alignment = [
                "Lead with clear value proposition and immediate CTA",
                "Show proof and trust elements before asking for contact",
                "Make phone/email contact effortless across mobile and desktop",
            ]

        logo_url_raw = str(raw.get("logo_url") or "").strip()
        logo_hint_url = str(note_signals.get("logo_url") or website_intel.get("logo_url") or "")
        logo_url = logo_url_raw if logo_url_raw.startswith(("http://", "https://")) else logo_hint_url

        offer_highlights = raw.get("offer_highlights") if isinstance(raw.get("offer_highlights"), list) else []
        offer_highlights = [str(item).strip() for item in offer_highlights if str(item).strip()][:5]
        if len(offer_highlights) < 3:
            offer_highlights = [
                "Fast, clear communication from first contact",
                "Transparent scope and pricing before work starts",
                "Professional execution with follow-through",
            ]

        brand_keywords = raw.get("brand_keywords") if isinstance(raw.get("brand_keywords"), list) else []
        brand_keywords = [str(item).strip() for item in brand_keywords if str(item).strip()][:6]
        if len(brand_keywords) < 3:
            hint_keywords = (
                requirements_hint.get("brand_keywords")
                if isinstance(requirements_hint.get("brand_keywords"), list)
                else []
            )
            brand_keywords.extend(str(item).strip() for item in hint_keywords if str(item).strip())
            brand_keywords = self._dedupe_list(brand_keywords)[:6]
        if len(brand_keywords) < 3:
            brand_keywords = ["credible", "responsive", "detail-focused", "local expertise"]

        service_packages_raw = (
            raw.get("service_packages") if isinstance(raw.get("service_packages"), list) else []
        )
        service_packages: list[dict[str, Any]] = []
        for entry in service_packages_raw:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            subtitle = str(entry.get("subtitle") or "").strip()
            highlights = (
                entry.get("highlights") if isinstance(entry.get("highlights"), list) else []
            )
            clean_highlights = [str(item).strip() for item in highlights if str(item).strip()][:4]
            if not name:
                continue
            service_packages.append(
                {
                    "name": name,
                    "subtitle": subtitle or "Customized around your goals and timeline.",
                    "highlights": clean_highlights
                    or ["Clear scope", "Reliable execution", "Consistent communication"],
                }
            )
        if len(service_packages) < 2:
            service_packages = []
            for service in services[:3]:
                service_packages.append(
                    {
                        "name": str(service.get("title") or "Core Service"),
                        "subtitle": str(service.get("description") or "Tailored for local needs."),
                        "highlights": [
                            *[
                                str(item).strip()
                                for item in (service.get("bullets") or [])
                                if str(item).strip()
                            ][:3]
                        ]
                        or ["Fast response", "Clear pricing", "Quality workmanship"],
                    }
                )
        if len(service_packages) < 2:
            service_packages = [
                {
                    "name": "Essential Service",
                    "subtitle": "Quick turnaround for the most common customer needs.",
                    "highlights": [
                        "Fast scheduling",
                        "Transparent recommendations",
                        "Reliable baseline coverage",
                    ],
                },
                {
                    "name": "Comprehensive Service",
                    "subtitle": "A deeper plan for long-term performance and peace of mind.",
                    "highlights": [
                        "Expanded scope options",
                        "Preventive best practices",
                        "Priority follow-through",
                    ],
                },
            ]

        testimonials_raw = raw.get("testimonials") if isinstance(raw.get("testimonials"), list) else []
        testimonials: list[dict[str, str]] = []
        for entry in testimonials_raw:
            if not isinstance(entry, dict):
                continue
            quote = str(entry.get("quote") or "").strip()
            author = str(entry.get("author") or "").strip()
            if not quote:
                continue
            testimonials.append(
                {
                    "quote": quote,
                    "author": author or "Local customer",
                }
            )
        if len(testimonials) < 2:
            themes = [str(item).strip() for item in (business.reviews_positive_themes or []) if str(item).strip()]
            for theme in themes[:3]:
                testimonials.append(
                    {
                        "quote": f"{business.business_name} delivered {theme.lower()} and made the process easy.",
                        "author": f"{business.city or 'Local'} client",
                    }
                )
        if len(testimonials) < 2:
            testimonials = [
                {
                    "quote": f"{business.business_name} handled everything professionally and kept us informed.",
                    "author": f"{business.city or 'Local'} customer",
                },
                {
                    "quote": "Great communication, strong results, and no surprises.",
                    "author": "Verified client",
                },
            ]

        social_links_raw = raw.get("social_links") if isinstance(raw.get("social_links"), list) else []
        social_links = [str(item).strip() for item in social_links_raw if str(item).strip()]
        note_social = (
            note_signals.get("social_links") if isinstance(note_signals.get("social_links"), list) else []
        )
        social_links.extend(str(item).strip() for item in note_social if str(item).strip())
        social_links = self._dedupe_list(social_links)[:6]

        ideal_customer = str(raw.get("ideal_customer") or "").strip()
        if not ideal_customer:
            ideal_customer = (
                f"Homeowners and local customers in {business.city or 'your area'} "
                f"who need dependable {business.category or 'service'} support."
            )

        service_area_copy = str(raw.get("service_area_copy") or "").strip()
        if not service_area_copy:
            service_area_copy = (
                f"Proudly serving {business.city or 'the local area'}"
                + (f", {business.state}" if business.state else "")
                + " and nearby neighborhoods."
            )

        return {
            "brand_voice": str(raw.get("brand_voice") or "Professional, local, and trustworthy.").strip(),
            "brand_keywords": brand_keywords,
            "hero_headline": str(raw.get("hero_headline") or business.business_name).strip(),
            "hero_subheadline": str(
                raw.get("hero_subheadline")
                or f"High-quality {business.category or 'local services'} in {business.city}, {business.state}."
            ).strip(),
            "about_summary": str(raw.get("about_summary") or business.business_description or "").strip(),
            "primary_cta": str(raw.get("primary_cta") or "Call Now").strip(),
            "secondary_cta": str(raw.get("secondary_cta") or "Get a Quote").strip(),
            "value_props": value_props,
            "trust_badges": trust_badges,
            "services": services,
            "process_steps": process_steps[:4],
            "faqs": faqs[:5],
            "logo_url": logo_url,
            "requirements_alignment": requirements_alignment,
            "ideal_customer": ideal_customer,
            "service_area_copy": service_area_copy,
            "offer_highlights": offer_highlights,
            "service_packages": service_packages[:3],
            "testimonials": testimonials[:4],
            "social_links": social_links,
            "palette": palette,
        }

    def _reinforce_with_intel(
        self,
        strategy: dict[str, Any],
        business: "Business",
        requirements_hint: dict[str, Any],
        note_signals: dict[str, Any],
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

        cta_focus = str(requirements_hint.get("cta_focus") or "").strip()
        if cta_focus:
            primary_cta = str(reinforced.get("primary_cta") or "").strip()
            secondary_cta = str(reinforced.get("secondary_cta") or "").strip()
            if not primary_cta:
                reinforced["primary_cta"] = cta_focus
            if not secondary_cta:
                reinforced["secondary_cta"] = "Get a Quote"

        trust_badges = reinforced.get("trust_badges") if isinstance(reinforced.get("trust_badges"), list) else []
        trust_badges = [str(item).strip() for item in trust_badges if str(item).strip()]
        trust_requirements = (
            requirements_hint.get("trust_requirements")
            if isinstance(requirements_hint.get("trust_requirements"), list)
            else []
        )
        trust_badges.extend(str(item).strip() for item in trust_requirements if str(item).strip())
        reinforced["trust_badges"] = self._dedupe_list(trust_badges)[:6]

        offer_highlights = (
            reinforced.get("offer_highlights") if isinstance(reinforced.get("offer_highlights"), list) else []
        )
        offer_highlights = [str(item).strip() for item in offer_highlights if str(item).strip()]
        offer_terms = note_signals.get("offer_terms") if isinstance(note_signals.get("offer_terms"), list) else []
        offer_highlights.extend(str(term).strip().title() for term in offer_terms if str(term).strip())
        reinforced["offer_highlights"] = self._dedupe_list(offer_highlights)[:5]

        brand_keywords = (
            reinforced.get("brand_keywords") if isinstance(reinforced.get("brand_keywords"), list) else []
        )
        brand_keywords = [str(item).strip() for item in brand_keywords if str(item).strip()]
        brand_keywords.extend(
            [
                str(item).strip()
                for item in (
                    requirements_hint.get("brand_keywords")
                    if isinstance(requirements_hint.get("brand_keywords"), list)
                    else []
                )
                if str(item).strip()
            ]
        )
        reinforced["brand_keywords"] = self._dedupe_list(brand_keywords)[:6]

        services = reinforced.get("services") if isinstance(reinforced.get("services"), list) else []
        service_keywords = (
            note_signals.get("service_keywords")
            if isinstance(note_signals.get("service_keywords"), list)
            else []
        )
        used_service_titles = {
            str(item.get("title") or "").strip().lower()
            for item in services
            if isinstance(item, dict)
        }
        for keyword in service_keywords:
            clean = str(keyword).strip()
            if not clean:
                continue
            title = clean.title()
            if title.lower() in used_service_titles:
                continue
            services.append(
                {
                    "title": title,
                    "description": (
                        f"Professional {clean} service tailored for "
                        f"{business.city or 'local'} customers."
                    ),
                    "bullets": ["Fast response", "Transparent scope", "Quality-first execution"],
                }
            )
            used_service_titles.add(title.lower())
            if len(services) >= 5:
                break
        reinforced["services"] = services[:6]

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
        reinforced["requirements_alignment"] = self._dedupe_list(requirements_alignment)[:6]

        social_links = (
            reinforced.get("social_links") if isinstance(reinforced.get("social_links"), list) else []
        )
        social_links = [str(item).strip() for item in social_links if str(item).strip()]
        note_social = (
            note_signals.get("social_links") if isinstance(note_signals.get("social_links"), list) else []
        )
        social_links.extend(str(item).strip() for item in note_social if str(item).strip())
        reinforced["social_links"] = self._dedupe_list(social_links)[:6]

        packages = (
            reinforced.get("service_packages")
            if isinstance(reinforced.get("service_packages"), list)
            else []
        )
        normalized_packages: list[dict[str, Any]] = []
        for package in packages:
            if not isinstance(package, dict):
                continue
            name = str(package.get("name") or "").strip()
            subtitle = str(package.get("subtitle") or "").strip()
            highlights = (
                package.get("highlights") if isinstance(package.get("highlights"), list) else []
            )
            clean_highlights = [str(item).strip() for item in highlights if str(item).strip()][:4]
            if not name:
                continue
            normalized_packages.append(
                {
                    "name": name,
                    "subtitle": subtitle or "Built around your requirements.",
                    "highlights": clean_highlights or ["Clear scope", "Fast response", "Reliable delivery"],
                }
            )
        if len(normalized_packages) < 2:
            normalized_packages = []
            for service in services[:3]:
                if not isinstance(service, dict):
                    continue
                name = str(service.get("title") or "").strip()
                if not name:
                    continue
                bullets = service.get("bullets") if isinstance(service.get("bullets"), list) else []
                normalized_packages.append(
                    {
                        "name": name,
                        "subtitle": str(service.get("description") or "Tailored for your goals.").strip(),
                        "highlights": [str(item).strip() for item in bullets if str(item).strip()][:3]
                        or ["Transparent scope", "Quality execution", "Local support"],
                    }
                )
        reinforced["service_packages"] = normalized_packages[:3]

        testimonials = (
            reinforced.get("testimonials")
            if isinstance(reinforced.get("testimonials"), list)
            else []
        )
        normalized_testimonials: list[dict[str, str]] = []
        for item in testimonials:
            if not isinstance(item, dict):
                continue
            quote = str(item.get("quote") or "").strip()
            author = str(item.get("author") or "").strip()
            if not quote:
                continue
            normalized_testimonials.append(
                {
                    "quote": quote,
                    "author": author or "Local customer",
                }
            )
        if len(normalized_testimonials) < 2:
            positive_themes = [str(item).strip() for item in (business.reviews_positive_themes or []) if str(item).strip()]
            for theme in positive_themes[:3]:
                normalized_testimonials.append(
                    {
                        "quote": f"The team was {theme.lower()} and delivered exactly what we needed.",
                        "author": f"{business.city or 'Local'} customer",
                    }
                )
        reinforced["testimonials"] = normalized_testimonials[:4]

        return reinforced

    def _fallback_from_intel(
        self,
        business: "Business",
        requirements_hint: dict[str, Any],
        note_signals: dict[str, Any],
    ) -> dict[str, Any]:
        city = str(business.city or "your area").strip()
        state = str(business.state or "").strip()
        location = f"{city}, {state}".strip(", ")
        category = str(business.category or "local service").strip()

        service_keywords = (
            note_signals.get("service_keywords")
            if isinstance(note_signals.get("service_keywords"), list)
            else []
        )
        clean_keywords = [str(item).strip() for item in service_keywords if str(item).strip()]
        lead_service = (clean_keywords[0] if clean_keywords else category).title()
        second_service = (clean_keywords[1] if len(clean_keywords) > 1 else "Maintenance").title()
        third_service = (clean_keywords[2] if len(clean_keywords) > 2 else "Emergency Support").title()

        trust_terms = (
            note_signals.get("trust_elements")
            if isinstance(note_signals.get("trust_elements"), list)
            else []
        )
        trust_terms = [str(item).replace("_", " ").title() for item in trust_terms if str(item).strip()]
        trust_badges = self._dedupe_list(
            [
                *trust_terms[:3],
                "Locally operated",
                "Clear communication",
                "Reliable scheduling",
            ]
        )[:6]

        cta_phrases = (
            note_signals.get("cta_phrases")
            if isinstance(note_signals.get("cta_phrases"), list)
            else []
        )
        primary_cta = str(cta_phrases[0]).strip() if cta_phrases else "Call for a Quote"
        secondary_cta = str(cta_phrases[1]).strip() if len(cta_phrases) > 1 else "Request Estimate"

        brand_keywords_hint = (
            requirements_hint.get("brand_keywords")
            if isinstance(requirements_hint.get("brand_keywords"), list)
            else []
        )
        brand_keywords = [str(item).strip() for item in brand_keywords_hint if str(item).strip()]
        if len(brand_keywords) < 3:
            brand_keywords.extend(["responsive", "credible", "detail-focused", "results-driven"])
        brand_keywords = self._dedupe_list(brand_keywords)[:6]

        return {
            "brand_voice": (
                f"Confident, practical, and customer-first communication for {location} clients."
            ),
            "brand_keywords": brand_keywords,
            "hero_headline": f"{business.business_name}: {lead_service} Specialists in {location}",
            "hero_subheadline": (
                f"From {lead_service.lower()} to {second_service.lower()}, we deliver reliable {category} "
                "with transparent scope and fast response."
            ),
            "about_summary": (
                business.business_description
                or (
                    f"{business.business_name} helps customers in {location} with dependable {category}. "
                    "The team focuses on communication, craftsmanship, and measurable outcomes."
                )
            ),
            "primary_cta": primary_cta,
            "secondary_cta": secondary_cta,
            "value_props": [
                f"Targeted {category} plans based on your exact needs",
                "Clear estimates before work begins",
                f"Reliable turnaround for {location} clients",
                "Professional support from first call through completion",
            ],
            "trust_badges": trust_badges,
            "services": [
                {
                    "title": lead_service,
                    "description": f"Focused {lead_service.lower()} solutions designed for lasting performance.",
                    "bullets": ["Diagnostic-first planning", "Quality materials", "Outcome verification"],
                },
                {
                    "title": second_service,
                    "description": f"High-quality {second_service.lower()} with a clear scope and timeline.",
                    "bullets": ["Transparent recommendations", "Scheduled updates", "Consistent workmanship"],
                },
                {
                    "title": third_service,
                    "description": f"Fast-response {third_service.lower()} when timing matters most.",
                    "bullets": ["Priority response", "Practical fixes", "Follow-up support"],
                },
            ],
            "process_steps": [
                {"title": "Discovery", "description": "We assess goals, timeline, and constraints."},
                {"title": "Plan", "description": "You get a clear scope, options, and next steps."},
                {"title": "Execute", "description": "Work is delivered with quality and communication."},
                {"title": "Validate", "description": "We review outcomes and confirm everything works as expected."},
            ],
            "faqs": [
                {
                    "question": "How quickly can you start?",
                    "answer": "Most jobs can begin shortly after scope confirmation and scheduling.",
                },
                {
                    "question": "Do you serve nearby areas?",
                    "answer": f"Yes, we support {location} and surrounding neighborhoods.",
                },
                {
                    "question": "How do I request pricing?",
                    "answer": "Call or message us to receive a clear quote and timeline.",
                },
            ],
            "requirements_alignment": [
                "Clear value proposition and CTA above the fold",
                "Trust and proof integrated before conversion asks",
                "Mobile-first contact flow with low friction",
            ],
            "ideal_customer": (
                f"Homeowners and businesses in {location} who value dependable {category} execution."
            ),
            "service_area_copy": f"Proudly serving {location} and nearby communities.",
            "offer_highlights": [
                "Transparent scope and pricing",
                "Fast, responsive communication",
                "Professional results backed by follow-through",
            ],
            "service_packages": [
                {
                    "name": f"{lead_service} Essentials",
                    "subtitle": "Fast baseline coverage for common requests.",
                    "highlights": ["Rapid scheduling", "Clear deliverables", "Quality checks"],
                },
                {
                    "name": f"{second_service} Complete",
                    "subtitle": "Deeper support for customers needing broader scope.",
                    "highlights": ["Expanded options", "Progress visibility", "End-to-end execution"],
                },
                {
                    "name": "Signature Support",
                    "subtitle": "Priority handling and premium follow-through for mission-critical work.",
                    "highlights": ["Priority response", "Senior oversight", "Post-completion support"],
                },
            ],
            "testimonials": [
                {
                    "quote": f"{business.business_name} communicated clearly and delivered exactly what we needed.",
                    "author": f"{city} customer",
                },
                {
                    "quote": "Professional team, efficient process, and strong final result.",
                    "author": "Verified local client",
                },
            ],
            "social_links": (
                note_signals.get("social_links")
                if isinstance(note_signals.get("social_links"), list)
                else []
            ),
        }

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
