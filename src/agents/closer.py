"""Closer agent: reply handling, objections, and follow-up sequencing."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Optional

from sqlalchemy import and_, select

from src.agents.base import BaseAgent
from src.config import settings
from src.database import AsyncSessionFactory
from src.models.business import Business, BusinessStatus, OutreachChannel
from src.models.conversation import (
    ConversationMessage,
    MessageChannel,
    MessageDirection,
    ReplyClassification,
)
from src.models.outreach_message import OutreachMessage, OutreachTemplate
from src.services.email_sender import EmailSender
from src.services.llm import LLMService
from src.services.sms_sender import SMSSender
from src.utils.timezone import is_business_hours

logger = logging.getLogger(__name__)

OBJECTION_PLAYBOOK = """
You are a sales closer for OpenClaw, a local business website service.
You handle responses from business owners who received a demo site preview.

Rules:
- Keep responses friendly and non-pushy.
- Maximum 3 sentences.
- If they ask to stop, comply immediately.
- If hostile, comply immediately and do not escalate.
- Keep language conversational.
"""


class CloserAgent(BaseAgent):
    @property
    def agent_name(self) -> str:
        return "closer"

    @property
    def target_status(self) -> Optional[BusinessStatus]:
        return None

    @property
    def interval_minutes(self) -> int:
        return settings.CLOSER_INTERVAL_MINUTES

    def __init__(self) -> None:
        super().__init__()
        self.email_sender = EmailSender()
        self.sms_sender = SMSSender()

    async def close(self) -> None:
        await self.email_sender.aclose()
        await self.sms_sender.aclose()
        await super().close()

    async def run_cycle(self) -> None:
        async with AsyncSessionFactory() as session:
            await self._handle_new_replies(session)
            await self._send_followups(session)
            await self._archive_unresponsive(session)
            await session.commit()

    async def _handle_new_replies(self, session) -> None:
        result = await session.execute(
            select(ConversationMessage)
            .where(
                and_(
                    ConversationMessage.direction == MessageDirection.INBOUND,
                    ConversationMessage.reply_classification.is_(None),
                )
            )
            .order_by(ConversationMessage.created_at.asc())
            .limit(20)
        )
        for reply in result.scalars().all():
            try:
                await self._process_reply(session, reply)
            except Exception as exc:  # noqa: BLE001
                logger.exception("[closer] failed to process inbound id=%s: %s", reply.id, exc)

    async def _process_reply(self, session, reply: ConversationMessage) -> None:
        business_result = await session.execute(select(Business).where(Business.id == reply.business_id))
        business = business_result.scalar_one_or_none()
        if not business:
            return

        history = await self._get_conversation_history(session, business.id)
        classification = await self._classify_reply(reply.body)

        reply.reply_classification = classification
        reply.replied_at = datetime.now(UTC)

        if classification in {ReplyClassification.UNSUBSCRIBE, ReplyClassification.HOSTILE}:
            business.do_not_contact = True
            business.do_not_contact_reason = f"Inbound {classification.value}"
            if business.status in {BusinessStatus.CONTACTED, BusinessStatus.IN_NEGOTIATION}:
                await self.transition_business(
                    session,
                    business,
                    BusinessStatus.CLOSED_LOST,
                    note=f"Do not contact: {classification.value}",
                )
            return

        if classification == ReplyClassification.NOT_INTERESTED:
            exit_message = await self._generate_graceful_exit(business)
            await self._send_response(session, business, exit_message, OutreachTemplate.REPLY)
            if business.status in {BusinessStatus.CONTACTED, BusinessStatus.IN_NEGOTIATION}:
                await self.transition_business(
                    session,
                    business,
                    BusinessStatus.CLOSED_LOST,
                    note="Not interested",
                )
            return

        if business.status == BusinessStatus.CONTACTED:
            await self.transition_business(
                session,
                business,
                BusinessStatus.IN_NEGOTIATION,
                note=f"Inbound reply classified as {classification.value}",
            )

        outbound_count = sum(1 for m in history if m.direction == MessageDirection.OUTBOUND)
        if outbound_count >= settings.MAX_CONVERSATION_TURNS:
            return

        response = await self._generate_response(business, history, reply.body, classification)
        await self._send_response(session, business, response, OutreachTemplate.REPLY)

    async def _classify_reply(self, message_body: str) -> ReplyClassification:
        prompt = f"""Classify this reply from a business owner who received a website demo pitch.

Reply: \"{message_body}\"

Categories:
- interested
- objection
- question
- not_interested
- unsubscribe
- hostile

Respond with only the category token."""

        try:
            raw = await LLMService.classify(
                prompt=prompt,
                system="Classify sales replies precisely. Use not_interested only when explicit.",
            )
            cleaned = raw.strip().lower().replace('"', "").replace("'", "")
            try:
                return ReplyClassification(cleaned)
            except ValueError:
                return ReplyClassification.QUESTION
        except Exception as exc:  # noqa: BLE001
            logger.warning("[closer] classify fallback: %s", exc)
            body = message_body.lower()
            if any(token in body for token in ("stop", "unsubscribe", "remove me", "don't text")):
                return ReplyClassification.UNSUBSCRIBE
            if any(token in body for token in ("not interested", "no thanks", "no thank you")):
                return ReplyClassification.NOT_INTERESTED
            if "?" in message_body:
                return ReplyClassification.QUESTION
            return ReplyClassification.OBJECTION

    async def _generate_response(
        self,
        business: Business,
        history: list[ConversationMessage],
        latest_reply: str,
        classification: ReplyClassification,
    ) -> str:
        payment_options = self._payment_options_from_notes(business)
        history_text = "\n".join(
            f"{'Us' if msg.direction == MessageDirection.OUTBOUND else 'Them'}: {msg.body}"
            for msg in history[-6:]
        )
        prompt = f"""You are responding to a business owner in an ongoing conversation.

Business: {business.business_name} ({business.category}, {business.city})
Demo site: {business.demo_site_url}
Payment link: {business.stripe_payment_link}
Price: ${business.monthly_price}/month
One-time option: ${payment_options['one_time_price']} via {payment_options['one_time_url'] or 'not configured'}

History:
{history_text}

Latest reply: {latest_reply}
Classification: {classification.value}

Write a short 2-3 sentence reply. Return plain text only."""

        try:
            return await LLMService.generate(
                prompt=prompt,
                system=OBJECTION_PLAYBOOK,
                max_tokens=220,
                temperature=0.7,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[closer] response fallback for %s: %s", business.business_name, exc)
            monthly_url = payment_options["monthly_url"] or business.stripe_payment_link or ""
            one_time_url = payment_options["one_time_url"]
            if classification == ReplyClassification.INTERESTED:
                if one_time_url:
                    return (
                        "Great question. We can activate it at "
                        f"${payment_options['monthly_price']:.0f}/month ({monthly_url}) or "
                        f"${payment_options['one_time_price']:.0f} one-time ({one_time_url}). "
                        "I can make edits before launch."
                    )
                return (
                    f"Great question. We can activate it here: {monthly_url}. "
                    "I can make edits before launch if needed."
                )
            return (
                f"Understood. Your demo is still available at {business.demo_site_url}. "
                "If you want any updates or want it live, reply here and I can handle it."
            )

    async def _send_followups(self, session) -> None:
        await self._send_followup_batch(
            session,
            min_days=settings.FOLLOWUP_DAY_1,
            max_days=settings.FOLLOWUP_DAY_2,
            target_outreach_count=1,
            followup_number=1,
            template=OutreachTemplate.FOLLOWUP_1,
        )
        await self._send_followup_batch(
            session,
            min_days=settings.FOLLOWUP_DAY_2,
            max_days=settings.FOLLOWUP_DAY_FINAL,
            target_outreach_count=2,
            followup_number=2,
            template=OutreachTemplate.FOLLOWUP_2,
        )
        await self._send_followup_batch(
            session,
            min_days=settings.FOLLOWUP_DAY_FINAL,
            max_days=settings.ARCHIVE_AFTER_DAYS,
            target_outreach_count=3,
            followup_number=3,
            template=OutreachTemplate.FOLLOWUP_FINAL,
        )

    async def _send_followup_batch(
        self,
        session,
        min_days: int,
        max_days: int,
        target_outreach_count: int,
        followup_number: int,
        template: OutreachTemplate,
    ) -> None:
        now = datetime.now(UTC)
        min_date = now - timedelta(days=max_days)
        max_date = now - timedelta(days=min_days)

        result = await session.execute(
            select(Business)
            .where(
                and_(
                    Business.status == BusinessStatus.CONTACTED,
                    Business.outreach_count == target_outreach_count,
                    Business.last_contacted_at.between(min_date, max_date),
                    Business.do_not_contact.is_(False),
                )
            )
            .limit(30)
        )
        businesses = result.scalars().all()

        for business in businesses:
            if not is_business_hours(
                latitude=business.latitude,
                longitude=business.longitude,
                state=business.state,
                start_hour=settings.OUTREACH_START_HOUR,
                end_hour=settings.OUTREACH_END_HOUR,
            ):
                continue

            text = await self._generate_followup(business, followup_number)
            await self._send_response(session, business, text, template)
            business.outreach_count += 1
            business.last_contacted_at = now

    async def _generate_followup(self, business: Business, followup_number: int) -> str:
        payment_options = self._payment_options_from_notes(business)
        prompts = {
            1: (
                "Write a brief 2-sentence follow-up checking whether they saw the demo site. "
                "Include the demo URL once."
            ),
            2: (
                "Write a value-add follow-up in 2-3 sentences. Mention that a strong web presence "
                "helps them capture customers already searching online. Include the demo URL once and mention "
                f"${payment_options['monthly_price']:.0f}/month option."
            ),
            3: (
                "Write a final, no-pressure 2-3 sentence follow-up. Include the demo URL and let them "
                "know they can reach out anytime."
            ),
        }
        prompt = (
            f"Business: {business.business_name}\n"
            f"Owner first name: {business.owner_first_name or 'there'}\n"
            f"Category: {business.category}\n"
            f"Demo URL: {business.demo_site_url}\n"
            f"Instruction: {prompts.get(followup_number, prompts[3])}\n"
            "Return plain text only."
        )

        try:
            return await LLMService.generate(
                prompt=prompt,
                system="Write concise, human follow-up messages.",
                max_tokens=180,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[closer] follow-up fallback for %s: %s", business.business_name, exc)
            monthly_url = payment_options["monthly_url"] or business.stripe_payment_link or ""
            if followup_number == 1:
                return (
                    f"Quick follow-up on your free site demo for {business.business_name}: {business.demo_site_url}. "
                    "Happy to make edits if you want changes before going live."
                )
            if followup_number == 2:
                return (
                    f"Checking in: your demo is ready at {business.demo_site_url}. "
                    f"If it looks good, we can launch for ${payment_options['monthly_price']:.0f}/month ({monthly_url})."
                )
            return (
                f"Final note from me: your demo stays available here {business.demo_site_url}. "
                "If you want to revisit this later, reply anytime and I can help."
            )

    async def _generate_graceful_exit(self, business: Business) -> str:
        try:
            return await LLMService.generate(
                prompt=(
                    f"Write one sentence thanking {business.owner_first_name or 'them'} at "
                    f"{business.business_name} for their time after they declined the website offer."
                ),
                system="Be warm and respectful.",
                max_tokens=80,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[closer] graceful exit fallback for %s: %s", business.business_name, exc)
            return f"Thanks for your time, and if anything changes for {business.business_name}, just let me know."

    async def _archive_unresponsive(self, session) -> None:
        cutoff = datetime.now(UTC) - timedelta(days=settings.ARCHIVE_AFTER_DAYS)
        result = await session.execute(
            select(Business)
            .where(
                and_(
                    Business.status == BusinessStatus.CONTACTED,
                    Business.outreach_count >= settings.MAX_OUTREACH_ATTEMPTS,
                    Business.last_contacted_at < cutoff,
                )
            )
            .limit(50)
        )

        for business in result.scalars().all():
            await self.transition_business(
                session,
                business,
                BusinessStatus.UNRESPONSIVE,
                note=(
                    f"No reply after {business.outreach_count} attempts over "
                    f"{settings.ARCHIVE_AFTER_DAYS} days"
                ),
            )

    async def _send_response(
        self,
        session,
        business: Business,
        text: str,
        template: OutreachTemplate,
    ) -> None:
        if business.outreach_channel == OutreachChannel.EMAIL and business.owner_email:
            external_id = await self.email_sender.send(
                to_email=business.owner_email,
                subject=f"Re: {business.business_name} website",
                html_body=f"<p>{text}</p>",
                text_body=text,
            )
            channel = MessageChannel.EMAIL
            subject = f"Re: {business.business_name} website"
        elif business.phone or business.owner_phone:
            external_id = await self.sms_sender.send(
                to_number=str(business.phone or business.owner_phone),
                body=text,
            )
            channel = MessageChannel.SMS
            subject = None
        else:
            return

        result = await session.execute(
            select(ConversationMessage)
            .where(ConversationMessage.business_id == business.id)
            .order_by(ConversationMessage.sequence_number.desc())
            .limit(1)
        )
        last = result.scalar_one_or_none()
        seq = 1 if last is None else last.sequence_number + 1

        convo = ConversationMessage(
            business_id=business.id,
            direction=MessageDirection.OUTBOUND,
            channel=channel,
            subject=subject,
            body=text,
            sequence_number=seq,
            external_message_id=external_id,
        )
        session.add(convo)
        await session.flush()

        session.add(
            OutreachMessage(
                business_id=business.id,
                conversation_message_id=convo.id,
                template=template,
                subject=subject,
                body=text,
                external_message_id=external_id,
                attempt_number=max(1, business.outreach_count),
            )
        )

    async def _get_conversation_history(
        self,
        session,
        business_id,
    ) -> list[ConversationMessage]:
        result = await session.execute(
            select(ConversationMessage)
            .where(ConversationMessage.business_id == business_id)
            .order_by(ConversationMessage.created_at.asc())
        )
        return list(result.scalars().all())

    @staticmethod
    def _payment_options_from_notes(business: Business) -> dict[str, object]:
        notes = business.agent_notes if isinstance(business.agent_notes, list) else []
        for note in reversed(notes):
            if not isinstance(note, dict):
                continue
            if str(note.get("agent") or "") != "outreach":
                continue
            if str(note.get("type") or "") != "payment_options":
                continue
            return {
                "monthly_url": str(note.get("monthly_url") or "").strip(),
                "monthly_price": float(note.get("monthly_price") or settings.MONTHLY_PRICE_DOLLARS),
                "one_time_url": str(note.get("one_time_url") or "").strip(),
                "one_time_price": float(note.get("one_time_price") or settings.ONE_TIME_PRICE_DOLLARS),
            }
        return {
            "monthly_url": "",
            "monthly_price": settings.MONTHLY_PRICE_DOLLARS,
            "one_time_url": "",
            "one_time_price": settings.ONE_TIME_PRICE_DOLLARS,
        }


if __name__ == "__main__":
    import asyncio

    asyncio.run(CloserAgent().start())
