"""Webhook handlers for Stripe, Resend, and Twilio."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import redis.asyncio as redis
from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import or_, select

from src.config import settings
from src.database import AsyncSessionFactory
from src.models.business import Business
from src.models.conversation import ConversationMessage, MessageChannel, MessageDirection
from src.models.payment import PaymentEvent, PaymentEventType
from src.services.stripe_client import StripeClient
from src.utils.async_close import close_maybe_async

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])


def _parse_iso8601(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _twilio_signature_base_url(request: Request) -> str:
    raw_url = str(request.url)
    split = urlsplit(raw_url)
    forwarded_host = request.headers.get("x-forwarded-host")
    forwarded_proto = request.headers.get("x-forwarded-proto")
    if not forwarded_host and not forwarded_proto:
        return raw_url
    scheme = forwarded_proto or split.scheme
    netloc = forwarded_host or split.netloc
    return urlunsplit((scheme, netloc, split.path, split.query, ""))


def _verify_twilio_signature(request: Request, form_data) -> bool:
    if not settings.TWILIO_VALIDATE_WEBHOOK_SIGNATURE:
        return True
    token = settings.TWILIO_AUTH_TOKEN
    signature = request.headers.get("x-twilio-signature", "")
    if not token or not signature:
        return False
    base_url = _twilio_signature_base_url(request)
    pairs = sorted((str(k), str(v)) for k, v in form_data.multi_items())
    data = base_url + "".join(f"{k}{v}" for k, v in pairs)
    digest = hmac.new(token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, signature)


@router.post("/stripe")
async def stripe_webhook(request: Request) -> dict[str, str]:
    payload = await request.body()
    signature = request.headers.get("stripe-signature", "")

    stripe_client = StripeClient()
    try:
        event = await stripe_client.verify_webhook_event(payload=payload, signature=signature)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Invalid Stripe webhook: {exc}") from exc

    event_id = str(event.get("id") or "")
    event_type = str(event.get("type") or "")
    obj = event.get("data", {}).get("object", {}) if isinstance(event.get("data"), dict) else {}

    async with AsyncSessionFactory() as session:
        existing = await session.execute(select(PaymentEvent).where(PaymentEvent.stripe_event_id == event_id))
        if existing.scalar_one_or_none() is not None:
            return {"status": "duplicate"}

        r = redis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            if event_type == "checkout.session.completed":
                business_id = str((obj.get("metadata") or {}).get("business_id") or "")
                if business_id:
                    try:
                        business_uuid = UUID(business_id)
                    except ValueError:
                        await session.commit()
                        return {"status": "invalid_business_id"}
                    await r.publish(
                        "openclaw:payment_received",
                        json.dumps(
                            {
                                "business_id": str(business_uuid),
                                "stripe_event_id": event_id,
                                "stripe_subscription_id": obj.get("subscription", ""),
                                "stripe_customer_id": obj.get("customer", ""),
                                "checkout_mode": obj.get("mode", ""),
                                "purchase_type": (obj.get("metadata") or {}).get("purchase_type", ""),
                                "amount_total": obj.get("amount_total"),
                            }
                        ),
                    )
                    session.add(
                        PaymentEvent(
                            business_id=business_uuid,
                            event_type=PaymentEventType.CHECKOUT_COMPLETED,
                            stripe_event_id=event_id,
                            stripe_customer_id=obj.get("customer"),
                            stripe_subscription_id=obj.get("subscription"),
                            payload=event,
                            status="queued",
                        )
                    )

            elif event_type == "invoice.payment_failed":
                customer_id = obj.get("customer")
                biz_result = await session.execute(
                    select(Business).where(Business.stripe_customer_id == customer_id)
                )
                business = biz_result.scalar_one_or_none()
                if business:
                    await r.publish(
                        "openclaw:payment_failed",
                        json.dumps({"business_id": str(business.id), "stripe_event_id": event_id}),
                    )
                    session.add(
                        PaymentEvent(
                            business_id=business.id,
                            event_type=PaymentEventType.INVOICE_PAYMENT_FAILED,
                            stripe_event_id=event_id,
                            stripe_customer_id=customer_id,
                            stripe_subscription_id=obj.get("subscription"),
                            payload=event,
                            status="queued",
                        )
                    )

            elif event_type == "customer.subscription.deleted":
                customer_id = obj.get("customer")
                biz_result = await session.execute(
                    select(Business).where(Business.stripe_customer_id == customer_id)
                )
                business = biz_result.scalar_one_or_none()
                if business:
                    await r.publish(
                        "openclaw:subscription_cancelled",
                        json.dumps({"business_id": str(business.id), "stripe_event_id": event_id}),
                    )
                    session.add(
                        PaymentEvent(
                            business_id=business.id,
                            event_type=PaymentEventType.SUBSCRIPTION_CANCELLED,
                            stripe_event_id=event_id,
                            stripe_customer_id=customer_id,
                            stripe_subscription_id=obj.get("id"),
                            payload=event,
                            status="queued",
                        )
                    )
        finally:
            await close_maybe_async(r, "aclose", "close")

        await session.commit()

    logger.info("Stripe webhook processed type=%s id=%s", event_type, event_id)
    return {"status": "ok"}


@router.post("/resend")
async def resend_webhook(request: Request) -> dict[str, str]:
    payload = await request.json()
    event_type = payload.get("type")
    email_data = payload.get("data", {})
    message_id = email_data.get("email_id") or email_data.get("id")

    if not message_id:
        return {"status": "ok"}

    async with AsyncSessionFactory() as session:
        msg_result = await session.execute(
            select(ConversationMessage).where(ConversationMessage.external_message_id == message_id)
        )
        msg = msg_result.scalar_one_or_none()
        if msg is None:
            return {"status": "ok"}

        event_at = _parse_iso8601(email_data.get("created_at"))

        if event_type == "email.opened":
            msg.opened_at = msg.opened_at or event_at
        elif event_type == "email.clicked":
            msg.clicked_at = msg.clicked_at or event_at
        elif event_type in {"email.bounced", "email.complained"}:
            biz_result = await session.execute(select(Business).where(Business.id == msg.business_id))
            business = biz_result.scalar_one_or_none()
            if business:
                business.do_not_contact = True
                business.do_not_contact_reason = f"Resend {event_type} for message {message_id}"

        await session.commit()

    return {"status": "ok"}


@router.post("/twilio")
async def twilio_webhook(request: Request) -> Response:
    form_data = await request.form()
    if not _verify_twilio_signature(request, form_data):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")

    from_number = str(form_data.get("From") or "").strip()
    body = str(form_data.get("Body") or "").strip()
    message_sid = str(form_data.get("MessageSid") or "").strip()

    if not from_number or not body:
        return Response(content="<Response></Response>", media_type="application/xml")

    async with AsyncSessionFactory() as session:
        biz_result = await session.execute(
            select(Business).where(
                or_(Business.phone == from_number, Business.owner_phone == from_number)
            )
        )
        business = biz_result.scalar_one_or_none()
        if business is None:
            logger.warning("No business found for inbound number %s", from_number)
            return Response(content="<Response></Response>", media_type="application/xml")

        last_result = await session.execute(
            select(ConversationMessage)
            .where(ConversationMessage.business_id == business.id)
            .order_by(ConversationMessage.sequence_number.desc())
            .limit(1)
        )
        last = last_result.scalar_one_or_none()
        next_seq = 1 if last is None else last.sequence_number + 1

        session.add(
            ConversationMessage(
                business_id=business.id,
                direction=MessageDirection.INBOUND,
                channel=MessageChannel.SMS,
                body=body,
                sequence_number=next_seq,
                external_message_id=message_sid,
            )
        )
        await session.commit()

    r = redis.from_url(settings.REDIS_URL, decode_responses=True)
    try:
        await r.publish(
            "openclaw:reply_received",
            json.dumps({"business_id": str(business.id), "channel": "sms"}),
        )
    finally:
        await close_maybe_async(r, "aclose", "close")

    return Response(content="<Response></Response>", media_type="application/xml")
