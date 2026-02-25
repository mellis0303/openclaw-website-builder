"""Stripe subscription and payment-link operations."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import stripe

from src.config import settings

logger = logging.getLogger(__name__)


class StripeClient:
    def __init__(self) -> None:
        if not settings.STRIPE_SECRET_KEY:
            raise RuntimeError("STRIPE_SECRET_KEY is required for Stripe operations")
        stripe.api_key = settings.STRIPE_SECRET_KEY

    async def create_payment_link(
        self,
        business_id: str,
        business_name: str,
        price_id: str | None = None,
        setup_price_id: str | None = None,
    ) -> str:
        recurring_price_id = price_id or settings.STRIPE_PRICE_ID
        one_time_setup_price_id = (
            setup_price_id if setup_price_id is not None else settings.STRIPE_SETUP_PRICE_ID
        )

        if not recurring_price_id:
            raise RuntimeError("Stripe price_id is required")

        line_items = []
        if one_time_setup_price_id:
            line_items.append({"price": one_time_setup_price_id, "quantity": 1})
        line_items.append({"price": recurring_price_id, "quantity": 1})

        def _create() -> stripe.PaymentLink:
            return stripe.PaymentLink.create(
                line_items=line_items,
                metadata={
                    "business_id": business_id,
                    "business_name": business_name,
                    "purchase_type": "monthly",
                },
                after_completion={
                    "type": "redirect",
                    "redirect": {"url": f"https://{settings.BASE_DOMAIN}/welcome?id={business_id}"},
                },
                allow_promotion_codes=True,
            )

        payment_link = await asyncio.to_thread(_create)
        logger.info("Payment link created for business_id=%s", business_id)
        return str(payment_link.url)

    async def create_one_time_payment_link(
        self,
        business_id: str,
        business_name: str,
        price_id: str | None = None,
    ) -> str:
        one_time_price_id = price_id or settings.STRIPE_ONE_TIME_PRICE_ID
        if not one_time_price_id:
            raise RuntimeError("One-time Stripe price_id is required")

        def _create() -> stripe.PaymentLink:
            return stripe.PaymentLink.create(
                line_items=[{"price": one_time_price_id, "quantity": 1}],
                metadata={
                    "business_id": business_id,
                    "business_name": business_name,
                    "purchase_type": "one_time",
                },
                after_completion={
                    "type": "redirect",
                    "redirect": {"url": f"https://{settings.BASE_DOMAIN}/welcome?id={business_id}"},
                },
                allow_promotion_codes=True,
            )

        payment_link = await asyncio.to_thread(_create)
        logger.info("One-time payment link created for business_id=%s", business_id)
        return str(payment_link.url)

    async def get_subscription(self, subscription_id: str) -> dict[str, Any]:
        def _retrieve() -> stripe.Subscription:
            return stripe.Subscription.retrieve(subscription_id)

        sub = await asyncio.to_thread(_retrieve)
        return {
            "id": sub.id,
            "status": sub.status,
            "current_period_end": sub.current_period_end,
            "cancel_at_period_end": sub.cancel_at_period_end,
        }

    async def cancel_subscription(self, subscription_id: str) -> None:
        def _cancel() -> None:
            stripe.Subscription.modify(subscription_id, cancel_at_period_end=True)

        await asyncio.to_thread(_cancel)
        logger.info("Stripe subscription %s scheduled for cancellation", subscription_id)

    async def verify_webhook_event(self, payload: bytes, signature: str) -> dict[str, Any]:
        if not settings.STRIPE_WEBHOOK_SECRET:
            raise RuntimeError("STRIPE_WEBHOOK_SECRET is required for webhook validation")

        def _construct() -> dict[str, Any]:
            return stripe.Webhook.construct_event(payload, signature, settings.STRIPE_WEBHOOK_SECRET)

        event = await asyncio.to_thread(_construct)
        return dict(event)
