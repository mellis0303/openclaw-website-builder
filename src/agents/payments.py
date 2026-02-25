"""Payments agent: post-sale automation and churn handling."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Optional
from uuid import UUID

from sqlalchemy import and_, select

from src.agents.base import BaseAgent
from src.config import settings
from src.database import AsyncSessionFactory
from src.models.business import Business, BusinessStatus
from src.models.payment import PaymentEvent, PaymentEventType
from src.services.email_sender import EmailSender
from src.services.stripe_client import StripeClient

logger = logging.getLogger(__name__)


class PaymentsAgent(BaseAgent):
    @property
    def agent_name(self) -> str:
        return "payments"

    @property
    def target_status(self) -> Optional[BusinessStatus]:
        return None

    @property
    def interval_minutes(self) -> int:
        return settings.PAYMENTS_INTERVAL_MINUTES

    def __init__(self) -> None:
        super().__init__()
        self.email_sender = EmailSender()
        self.stripe_client = StripeClient()
        self._subscribed = False

    async def close(self) -> None:
        await self.email_sender.aclose()
        await super().close()

    async def run_cycle(self) -> None:
        if not self._subscribed:
            for channel in (
                "openclaw:payment_received",
                "openclaw:payment_failed",
                "openclaw:subscription_cancelled",
            ):
                await self.subscribe(channel)
            self._subscribed = True

        for msg in await self.read_messages(timeout=0.6):
            await self._process_message(msg)

        async with AsyncSessionFactory() as session:
            await self._handle_churn(session)
            await session.commit()

    async def _process_message(self, message: dict[str, object]) -> None:
        channel = str(message.get("channel") or "")
        data_raw = message.get("data")
        try:
            payload = json.loads(str(data_raw)) if isinstance(data_raw, str) else dict(data_raw or {})
        except Exception:  # noqa: BLE001
            logger.warning("[payments] invalid message payload channel=%s payload=%s", channel, data_raw)
            return

        business_id = str(payload.get("business_id") or "")
        if not business_id:
            return
        try:
            UUID(business_id)
        except ValueError:
            logger.warning("[payments] invalid business_id in message: %s", business_id)
            return

        if channel == "openclaw:payment_received":
            await self.process_successful_payment(
                business_id=business_id,
                stripe_subscription_id=str(payload.get("stripe_subscription_id") or ""),
                stripe_customer_id=str(payload.get("stripe_customer_id") or ""),
                stripe_event_id=str(payload.get("stripe_event_id") or ""),
                checkout_mode=str(payload.get("checkout_mode") or ""),
                purchase_type=str(payload.get("purchase_type") or ""),
            )
        elif channel == "openclaw:payment_failed":
            await self.process_payment_failed(
                business_id=business_id,
                stripe_event_id=str(payload.get("stripe_event_id") or ""),
            )
        elif channel == "openclaw:subscription_cancelled":
            await self.process_subscription_cancelled(
                business_id=business_id,
                stripe_event_id=str(payload.get("stripe_event_id") or ""),
            )

    async def process_successful_payment(
        self,
        business_id: str,
        stripe_subscription_id: str,
        stripe_customer_id: str,
        stripe_event_id: str = "",
        checkout_mode: str = "",
        purchase_type: str = "",
    ) -> None:
        business_uuid = UUID(business_id)
        async with AsyncSessionFactory() as session:
            result = await session.execute(select(Business).where(Business.id == business_uuid))
            business = result.scalar_one_or_none()
            if not business:
                logger.error("[payments] business not found id=%s", business_id)
                return

            business.stripe_subscription_id = stripe_subscription_id
            business.stripe_customer_id = stripe_customer_id
            is_one_time = purchase_type == "one_time" or checkout_mode == "payment" or not stripe_subscription_id
            business.payment_status = "paid_one_time" if is_one_time else "active"
            if is_one_time:
                business.monthly_price = settings.ONE_TIME_PRICE_DOLLARS
            business.closed_at = datetime.now(UTC)
            business.production_domain = self._resolve_production_url(business)

            if business.status in {BusinessStatus.CONTACTED, BusinessStatus.IN_NEGOTIATION}:
                await self.transition_business(
                    session,
                    business,
                    BusinessStatus.CLOSED_WON,
                    note=f"Payment received subscription={stripe_subscription_id}",
                )

            if stripe_event_id:
                event_result = await session.execute(
                    select(PaymentEvent).where(PaymentEvent.stripe_event_id == stripe_event_id)
                )
                existing_event = event_result.scalar_one_or_none()
                if existing_event:
                    existing_event.status = "processed"
                    existing_event.error_message = None
                    existing_event.business_id = existing_event.business_id or business.id
                    existing_event.stripe_customer_id = stripe_customer_id or existing_event.stripe_customer_id
                    existing_event.stripe_subscription_id = (
                        stripe_subscription_id or existing_event.stripe_subscription_id
                    )
                else:
                    session.add(
                        PaymentEvent(
                            business_id=business.id,
                            event_type=PaymentEventType.CHECKOUT_COMPLETED,
                            stripe_event_id=stripe_event_id,
                            stripe_customer_id=stripe_customer_id,
                            stripe_subscription_id=stripe_subscription_id,
                            payload={
                                "business_id": str(business_uuid),
                                "stripe_customer_id": stripe_customer_id,
                                "stripe_subscription_id": stripe_subscription_id,
                                "checkout_mode": checkout_mode,
                                "purchase_type": purchase_type,
                            },
                            status="processed",
                        )
                    )

            if business.owner_email:
                await self.email_sender.send(
                    to_email=business.owner_email,
                    subject=f"Your {business.business_name} website is live",
                    html_body=self._welcome_email_html(business),
                )

            await session.commit()

    async def process_payment_failed(self, business_id: str, stripe_event_id: str = "") -> None:
        business_uuid = UUID(business_id)
        async with AsyncSessionFactory() as session:
            result = await session.execute(select(Business).where(Business.id == business_uuid))
            business = result.scalar_one_or_none()
            if not business:
                return

            business.payment_status = "past_due"
            if stripe_event_id:
                event_result = await session.execute(
                    select(PaymentEvent).where(PaymentEvent.stripe_event_id == stripe_event_id)
                )
                existing_event = event_result.scalar_one_or_none()
                if existing_event:
                    existing_event.status = "processed"
                    existing_event.error_message = None
                    existing_event.business_id = existing_event.business_id or business.id
                else:
                    session.add(
                        PaymentEvent(
                            business_id=business.id,
                            event_type=PaymentEventType.INVOICE_PAYMENT_FAILED,
                            stripe_event_id=stripe_event_id,
                            stripe_customer_id=business.stripe_customer_id,
                            stripe_subscription_id=business.stripe_subscription_id,
                            payload={"business_id": str(business_uuid)},
                            status="processed",
                        )
                    )

            if business.owner_email:
                await self.email_sender.send(
                    to_email=business.owner_email,
                    subject=f"Payment issue for {business.business_name} website",
                    html_body=(
                        f"<p>Hi {business.owner_first_name or 'there'},</p>"
                        f"<p>We were unable to process your latest payment for "
                        f"<strong>{business.business_name}</strong>. "
                        "Please update your payment method to keep the site active.</p>"
                        "<p>Reply if you need help and we will take care of it quickly.</p>"
                    ),
                )

            await session.commit()

    async def process_subscription_cancelled(self, business_id: str, stripe_event_id: str = "") -> None:
        business_uuid = UUID(business_id)
        async with AsyncSessionFactory() as session:
            result = await session.execute(select(Business).where(Business.id == business_uuid))
            business = result.scalar_one_or_none()
            if not business:
                return

            business.payment_status = "cancelled"
            if stripe_event_id:
                event_result = await session.execute(
                    select(PaymentEvent).where(PaymentEvent.stripe_event_id == stripe_event_id)
                )
                existing_event = event_result.scalar_one_or_none()
                if existing_event:
                    existing_event.status = "processed"
                    existing_event.error_message = None
                    existing_event.business_id = existing_event.business_id or business.id
                else:
                    session.add(
                        PaymentEvent(
                            business_id=business.id,
                            event_type=PaymentEventType.SUBSCRIPTION_CANCELLED,
                            stripe_event_id=stripe_event_id,
                            stripe_customer_id=business.stripe_customer_id,
                            stripe_subscription_id=business.stripe_subscription_id,
                            payload={"business_id": str(business_uuid)},
                            status="processed",
                        )
                    )

            await session.commit()
            logger.info("[payments] subscription cancelled business=%s", business.business_name)

    async def _handle_churn(self, session) -> None:
        result = await session.execute(
            select(Business).where(
                and_(
                    Business.status == BusinessStatus.CLOSED_WON,
                    Business.payment_status == "past_due",
                )
            )
        )
        for business in result.scalars().all():
            if not business.stripe_subscription_id:
                continue
            sub = await self.stripe_client.get_subscription(business.stripe_subscription_id)
            status = str(sub.get("status") or "")
            if status in {"active", "trialing", "past_due", "canceled", "unpaid"}:
                business.payment_status = "cancelled" if status in {"canceled", "unpaid"} else status

        closed_won_result = await session.execute(
            select(Business).where(Business.status == BusinessStatus.CLOSED_WON)
        )
        for business in closed_won_result.scalars().all():
            desired_url = self._resolve_production_url(business)
            if not business.production_domain:
                business.production_domain = desired_url

    @staticmethod
    def _welcome_email_html(business: Business) -> str:
        live_url = PaymentsAgent._normalize_url(business.production_domain)
        plan_line = (
            "Your one-time website purchase has been confirmed."
            if business.payment_status == "paid_one_time"
            else "Your monthly subscription is active."
        )
        return f"""
        <div style=\"font-family: system-ui, -apple-system, Segoe UI, sans-serif; max-width: 640px; margin: 0 auto;\">
          <h2>Your website is live</h2>
          <p>Hi {business.owner_first_name or 'there'},</p>
          <p>{plan_line}</p>
          <p>Your <strong>{business.business_name}</strong> site is now published and active:</p>
          <p><a href=\"{live_url}\">{live_url}</a></p>
          <p>If you want any edits, reply to this email and we will handle them quickly.</p>
          <p>Thanks for choosing OpenClaw.</p>
        </div>
        """

    @staticmethod
    def _normalize_url(value: str | None) -> str:
        if value and value.startswith(("http://", "https://")):
            return value
        if value:
            return f"https://{value}"
        return f"https://{settings.BASE_DOMAIN}"

    @staticmethod
    def _resolve_production_url(business: Business) -> str:
        if business.demo_site_url:
            return business.demo_site_url
        if business.demo_site_slug:
            base = settings.DEMO_SITE_BASE_URL.strip().rstrip("/")
            if base:
                return f"{base}/demo/{business.demo_site_slug}"
        return f"https://{settings.BASE_DOMAIN}"


if __name__ == "__main__":
    import asyncio

    asyncio.run(PaymentsAgent().start())
