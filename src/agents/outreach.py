"""Outreach agent: initial personalized contact."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Optional

import httpx
from sqlalchemy import select

from src.agents.base import BaseAgent
from src.config import settings
from src.database import AsyncSessionFactory
from src.models.business import Business, BusinessStatus, OutreachChannel
from src.models.conversation import ConversationMessage, MessageChannel, MessageDirection
from src.models.demo_site import DemoSite
from src.models.outreach_message import OutreachMessage, OutreachTemplate
from src.services.email_sender import EmailSender
from src.services.llm import LLMService
from src.services.sms_sender import SMSSender
from src.services.stripe_client import StripeClient
from src.utils.rate_limiter import RateLimiter
from src.utils.timezone import is_business_hours

logger = logging.getLogger(__name__)


class OutreachAgent(BaseAgent):
    @property
    def agent_name(self) -> str:
        return "outreach"

    @property
    def target_status(self) -> Optional[BusinessStatus]:
        return BusinessStatus.SITE_BUILT

    @property
    def interval_minutes(self) -> int:
        return settings.OUTREACH_INTERVAL_MINUTES

    def __init__(self) -> None:
        super().__init__()
        self.email_sender = EmailSender()
        self.sms_sender = SMSSender()
        self.stripe_client = StripeClient()
        self.rate_limiter = RateLimiter()
        self._http = httpx.AsyncClient(timeout=8, follow_redirects=True)

    async def close(self) -> None:
        await self.email_sender.aclose()
        await self.sms_sender.aclose()
        await self.rate_limiter.close()
        await self._http.aclose()
        await super().close()

    async def run_cycle(self) -> None:
        async with AsyncSessionFactory() as session:
            candidates = await self.get_pending_businesses(session, limit=40)
            businesses = sorted(candidates, key=self._outreach_priority_score, reverse=True)[:10]
            if not businesses:
                return

            for business in businesses:
                try:
                    if not is_business_hours(
                        latitude=business.latitude,
                        longitude=business.longitude,
                        state=business.state,
                        start_hour=settings.OUTREACH_START_HOUR,
                        end_hour=settings.OUTREACH_END_HOUR,
                    ):
                        continue

                    if business.outreach_channel == OutreachChannel.EMAIL:
                        allowed = await self.rate_limiter.is_allowed(
                            "email_daily", settings.EMAIL_DAILY_LIMIT, 86_400
                        )
                        if not allowed:
                            logger.warning("[outreach] email daily cap reached")
                            break

                    if not await self._has_live_demo(session, business):
                        logger.warning(
                            "[outreach] skipping %s because demo is not live/available",
                            business.business_name,
                        )
                        notes = list(business.agent_notes or [])
                        notes.append(
                            {
                                "agent": self.agent_name,
                                "note": "Outreach skipped: demo site unavailable",
                                "at": datetime.now(UTC).isoformat(),
                            }
                        )
                        business.agent_notes = notes
                        continue

                    await self._send_outreach(session, business)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("[outreach] failed for %s: %s", business.business_name, exc)
                    await self._log_action(
                        "outreach_failed",
                        status="failure",
                        business_id=business.id,
                        error_message=str(exc),
                        session=session,
                    )

            await session.commit()

    @staticmethod
    def _extract_note_payload(
        business: Business,
        agent: str,
        note_type: str,
        payload_key: str | None = None,
    ) -> dict[str, object]:
        notes = business.agent_notes if isinstance(business.agent_notes, list) else []
        for note in reversed(notes):
            if not isinstance(note, dict):
                continue
            if str(note.get("agent") or "") != agent:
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

    def _outreach_priority_score(self, business: Business) -> float:
        signal_quality = self._extract_note_payload(business, "intel", "signal_quality")
        site_quality = self._extract_note_payload(business, "builder", "site_quality")
        contact_quality = self._extract_note_payload(business, "intel", "contact_quality")

        signal_score = float(signal_quality.get("score") or 0)
        site_score = float(site_quality.get("score") or 0)
        contact_score = float(contact_quality.get("contact_score") or 0)
        score = signal_score * 0.4 + site_score * 0.4 + contact_score * 0.2
        score += min(float(business.review_count or 0) / 8.0, 8.0)
        if business.owner_email:
            score += 5.0
        if business.phone or business.owner_phone:
            score += 3.0
        return score

    async def _send_outreach(self, session, business: Business) -> None:
        business.demo_site_url = self._preferred_outreach_demo_url(business)
        payment_options = await self._ensure_payment_options(business)
        if not self._has_any_payment_option(payment_options):
            logger.warning(
                "[outreach] skipping %s because no payment options are available",
                business.business_name,
            )
            notes = list(business.agent_notes or [])
            notes.append(
                {
                    "agent": self.agent_name,
                    "type": "outreach_blocked",
                    "at": datetime.now(UTC).isoformat(),
                    "reason": "missing_payment_links",
                }
            )
            business.agent_notes = notes
            return
        self._adjust_outreach_channel(business)

        if business.outreach_channel == OutreachChannel.EMAIL and business.owner_email:
            message = await self._generate_email(business, payment_options)
            message = self._ensure_email_contains_required_links(message, business, payment_options)
            external_id = await self.email_sender.send(
                to_email=business.owner_email,
                subject=str(message["subject"]),
                html_body=str(message["html_body"]),
                text_body=str(message.get("body") or ""),
                reply_to=settings.EMAIL_FROM_ADDRESS,
            )
            body_for_db = str(message.get("body") or message["html_body"])
            channel = MessageChannel.EMAIL
            subject = str(message["subject"])
        elif (business.phone or business.owner_phone) and business.outreach_channel == OutreachChannel.SMS:
            message = await self._generate_sms(business, payment_options)
            message = self._ensure_sms_contains_required_links(message, business, payment_options)
            external_id = await self.sms_sender.send(
                to_number=str(business.phone or business.owner_phone),
                body=str(message["body"]),
            )
            body_for_db = str(message["body"])
            channel = MessageChannel.SMS
            subject = None
        else:
            raise RuntimeError("Business missing valid outreach destination")

        convo = ConversationMessage(
            business_id=business.id,
            direction=MessageDirection.OUTBOUND,
            channel=channel,
            subject=subject,
            body=body_for_db,
            sequence_number=1,
            external_message_id=external_id,
        )
        session.add(convo)
        await session.flush()

        session.add(
            OutreachMessage(
                business_id=business.id,
                conversation_message_id=convo.id,
                template=OutreachTemplate.INITIAL,
                subject=subject,
                body=body_for_db,
                external_message_id=external_id,
                attempt_number=1,
            )
        )

        now = datetime.now(UTC)
        business.first_contacted_at = now
        business.last_contacted_at = now
        business.outreach_count = 1

        await self.transition_business(
            session,
            business,
            BusinessStatus.CONTACTED,
            note=f"Initial outreach via {channel.value}",
        )
        await self.publish_event("openclaw:contacted", str(business.id))

    async def _has_live_demo(self, session, business: Business) -> bool:
        if not business.demo_site_slug:
            return False
        result = await session.execute(
            select(DemoSite.id)
            .where(DemoSite.business_id == business.id)
            .where(DemoSite.slug == business.demo_site_slug)
            .where(DemoSite.html_content.is_not(None))
            .where((DemoSite.expires_at.is_(None)) | (DemoSite.expires_at > datetime.now(UTC)))
            .order_by(DemoSite.created_at.desc())
            .limit(1)
        )
        if result.scalar_one_or_none() is None:
            return False

        preferred_url = self._preferred_outreach_demo_url(business)
        if not preferred_url.startswith(("http://", "https://")):
            return False

        try:
            response = await self._http.get(preferred_url)
            if response.status_code < 400:
                business.demo_site_url = preferred_url
                return True
        except Exception as exc:  # noqa: BLE001
            logger.info("[outreach] demo check failed for %s: %s", preferred_url, exc)

        fallback = self._api_demo_url(business.demo_site_slug)
        if fallback and fallback != preferred_url:
            try:
                response = await self._http.get(fallback)
                if response.status_code < 400:
                    business.demo_site_url = fallback
                    return True
            except Exception as exc:  # noqa: BLE001
                logger.info("[outreach] fallback demo check failed for %s: %s", fallback, exc)

        return False

    @staticmethod
    def _api_demo_url(slug: str | None) -> str:
        if not slug:
            return ""
        base = settings.DEMO_SITE_BASE_URL.strip().rstrip("/")
        if not base:
            return ""
        return f"{base}/demo/{slug}"

    @staticmethod
    def _preferred_outreach_demo_url(business: Business) -> str:
        api_url = OutreachAgent._api_demo_url(business.demo_site_slug)
        if api_url:
            return api_url
        return str(business.demo_site_url or "").strip()

    @staticmethod
    def _adjust_outreach_channel(business: Business) -> None:
        email = str(business.owner_email or "").strip().lower()
        if not email or "@" not in email:
            return
        local = email.split("@", 1)[0]
        if local in {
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
        } and (business.phone or business.owner_phone):
            business.outreach_channel = OutreachChannel.SMS

    async def _ensure_payment_options(self, business: Business) -> dict[str, object]:
        monthly_link = business.stripe_payment_link or ""
        if not monthly_link:
            try:
                monthly_link = await self.stripe_client.create_payment_link(
                    business_id=str(business.id),
                    business_name=business.business_name,
                    price_id=settings.STRIPE_PRICE_ID,
                )
                business.stripe_payment_link = monthly_link
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[outreach] failed to create monthly Stripe link for %s: %s",
                    business.business_name,
                    exc,
                )
        business.monthly_price = settings.MONTHLY_PRICE_DOLLARS

        one_time_link = ""
        notes = list(business.agent_notes or [])
        for note in reversed(notes):
            if not isinstance(note, dict):
                continue
            if str(note.get("agent") or "") != self.agent_name:
                continue
            if str(note.get("type") or "") != "payment_options":
                continue
            existing = str(note.get("one_time_url") or "").strip()
            if existing:
                one_time_link = existing
                break

        if settings.STRIPE_ONE_TIME_PRICE_ID and not one_time_link:
            try:
                one_time_link = await self.stripe_client.create_one_time_payment_link(
                    business_id=str(business.id),
                    business_name=business.business_name,
                    price_id=settings.STRIPE_ONE_TIME_PRICE_ID,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "[outreach] failed to create one-time Stripe link for %s: %s",
                    business.business_name,
                    exc,
                )

        notes.append(
            {
                "agent": self.agent_name,
                "type": "payment_options",
                "at": datetime.now(UTC).isoformat(),
                "monthly_url": monthly_link,
                "monthly_price": settings.MONTHLY_PRICE_DOLLARS,
                "one_time_url": one_time_link,
                "one_time_price": settings.ONE_TIME_PRICE_DOLLARS,
            }
        )
        business.agent_notes = notes

        return {
            "monthly_url": monthly_link,
            "monthly_price": settings.MONTHLY_PRICE_DOLLARS,
            "one_time_url": one_time_link,
            "one_time_price": settings.ONE_TIME_PRICE_DOLLARS,
        }

    @staticmethod
    def _has_any_payment_option(payment_options: dict[str, object]) -> bool:
        monthly = str(payment_options.get("monthly_url") or "").strip()
        one_time = str(payment_options.get("one_time_url") or "").strip()
        return bool(monthly or one_time)

    @staticmethod
    def _ensure_email_contains_required_links(
        message: dict[str, object],
        business: Business,
        payment_options: dict[str, object],
    ) -> dict[str, str]:
        subject = str(message.get("subject") or f"Website demo for {business.business_name}").strip()
        body = str(message.get("body") or "").strip()
        html_body = str(message.get("html_body") or "").strip()
        demo_url = str(business.demo_site_url or "").strip()
        monthly_url = str(payment_options.get("monthly_url") or "").strip()
        one_time_url = str(payment_options.get("one_time_url") or "").strip()

        lines: list[str] = [line for line in body.splitlines() if line.strip()]
        if demo_url and demo_url not in body:
            lines.append(f"Demo: {demo_url}")
        if monthly_url and monthly_url not in body:
            lines.append(f"Monthly option: {monthly_url}")
        if one_time_url and one_time_url not in body:
            lines.append(f"One-time option: {one_time_url}")
        if not lines:
            lines = [
                f"Hi {business.owner_first_name or 'there'},",
                f"I built a free website demo for {business.business_name}: {demo_url}",
            ]
            if monthly_url:
                lines.append(f"Monthly option: {monthly_url}")
            if one_time_url:
                lines.append(f"One-time option: {one_time_url}")
        normalized_body = "\n".join(lines)
        if not html_body:
            html_body = "<p>" + "</p><p>".join(lines) + "</p>"
        else:
            if demo_url and demo_url not in html_body:
                html_body += f"<p>Demo: <a href=\"{demo_url}\">{demo_url}</a></p>"
            if monthly_url and monthly_url not in html_body:
                html_body += f"<p>Monthly option: <a href=\"{monthly_url}\">{monthly_url}</a></p>"
            if one_time_url and one_time_url not in html_body:
                html_body += f"<p>One-time option: <a href=\"{one_time_url}\">{one_time_url}</a></p>"
        return {"subject": subject, "body": normalized_body, "html_body": html_body}

    @staticmethod
    def _ensure_sms_contains_required_links(
        message: dict[str, object],
        business: Business,
        payment_options: dict[str, object],
    ) -> dict[str, str]:
        body = str(message.get("body") or "").strip()
        demo_url = str(business.demo_site_url or "").strip()
        monthly_url = str(payment_options.get("monthly_url") or "").strip()
        one_time_url = str(payment_options.get("one_time_url") or "").strip()

        parts = [body] if body else []
        if demo_url and demo_url not in body:
            parts.append(f"Demo: {demo_url}")
        if monthly_url and monthly_url not in body:
            parts.append(f"Monthly: {monthly_url}")
        if one_time_url and one_time_url not in body:
            parts.append(f"One-time: {one_time_url}")
        if not parts:
            parts = [f"Demo for {business.business_name}: {demo_url}"]
            if monthly_url:
                parts.append(f"Monthly: {monthly_url}")
        normalized = " ".join(part.strip() for part in parts if part.strip())
        return {"body": normalized[:300]}

    async def _generate_email(
        self,
        business: Business,
        payment_options: dict[str, object],
    ) -> dict[str, object]:
        first_name = business.owner_first_name or business.owner_name or "there"
        monthly_url = str(payment_options.get("monthly_url") or "")
        monthly_price = float(payment_options.get("monthly_price") or settings.MONTHLY_PRICE_DOLLARS)
        one_time_url = str(payment_options.get("one_time_url") or "")
        one_time_price = float(payment_options.get("one_time_price") or settings.ONE_TIME_PRICE_DOLLARS)
        prompt = f"""Write a concise, personalized cold outreach email (<=150 words).

Recipient: {first_name} (owner of {business.business_name})
Business type: {business.category}
Location: {business.city}, {business.state}
Rating: {business.avg_rating}/5 with {business.review_count} reviews
Customer praise: {', '.join(business.reviews_positive_themes or ['great service'])}
Competitor with website: {business.competitor_with_website or 'nearby competitors'}
Demo site URL: {business.demo_site_url}
Monthly payment link: {monthly_url}
Monthly price: ${monthly_price}
One-time payment link: {one_time_url or 'not available'}
One-time price: ${one_time_price}

Required structure:
1) Personalized opener
2) Problem: no strong Google web presence
3) Solution: free demo already built
4) CTA with both options: ${monthly_price}/month OR ${one_time_price} one-time (if one-time link available)
5) No-pressure close

Return JSON:
{{"subject": "...", "body": "...", "html_body": "..."}}
"""

        try:
            return await LLMService.generate_json(
                prompt=prompt,
                system=(
                    "You write direct, conversational outreach for local business owners. "
                    "Short sentences, no hype, no clickbait."
                ),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[outreach] email generation fallback for %s: %s", business.business_name, exc)
            subject = f"Built a free website demo for {business.business_name}"
            option_chunks: list[str] = []
            if monthly_url:
                option_chunks.append(f"${monthly_price:.0f}/month ({monthly_url})")
            else:
                option_chunks.append(f"${monthly_price:.0f}/month")
            if one_time_url:
                option_chunks.append(f"${one_time_price:.0f} one-time ({one_time_url})")
            options_line = " or ".join(option_chunks)
            body = (
                f"Hi {first_name}, I built a free website demo for {business.business_name}: {business.demo_site_url}. "
                f"It is designed to help capture more local leads and calls. Go live for {options_line}. "
                "If you want tweaks before going live, reply here and I can update it."
            )
            return {"subject": subject, "body": body, "html_body": f"<p>{body}</p>"}

    async def _generate_sms(
        self,
        business: Business,
        payment_options: dict[str, object],
    ) -> dict[str, object]:
        first_name = business.owner_first_name or "there"
        monthly_url = str(payment_options.get("monthly_url") or "")
        monthly_price = float(payment_options.get("monthly_price") or settings.MONTHLY_PRICE_DOLLARS)
        one_time_url = str(payment_options.get("one_time_url") or "")
        one_time_price = float(payment_options.get("one_time_price") or settings.ONE_TIME_PRICE_DOLLARS)
        prompt = f"""Write an SMS under 300 characters.
Recipient: {first_name} at {business.business_name} ({business.category}).
Mention you built a free demo website, include the demo URL, and ask if they want it live.
Mention options: ${monthly_price}/month link ({monthly_url}) and one-time ${one_time_price} ({one_time_url or 'n/a'}).
Demo URL: {business.demo_site_url}

Return JSON: {{"body": "..."}}
"""

        try:
            return await LLMService.generate_json(
                prompt=prompt,
                system="Write concise, friendly SMS outreach. Include each URL once.",
                max_tokens=200,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[outreach] sms generation fallback for %s: %s", business.business_name, exc)
            pricing = f"${monthly_price:.0f}/mo {monthly_url}".strip()
            if one_time_url:
                pricing = f"{pricing} or ${one_time_price:.0f} one-time {one_time_url}".strip()
            body = (
                f"Hi {first_name}, I built a free website demo for {business.business_name}: {business.demo_site_url}. "
                f"If you want it live: {pricing}. Want me to turn it on?".strip()
            )
            return {"body": body[:300]}


if __name__ == "__main__":
    import asyncio

    asyncio.run(OutreachAgent().start())
