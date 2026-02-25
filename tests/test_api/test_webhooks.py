"""Webhook route tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from src.api.main import app
from src.config import settings
from src.models.business import Business, BusinessStatus
from src.models.conversation import ConversationMessage, MessageDirection


class FakeRedis:
    def __init__(self):
        self.messages: list[tuple[str, str]] = []

    async def publish(self, channel: str, message: str) -> int:
        self.messages.append((channel, message))
        return 1

    async def aclose(self) -> None:
        return None


def test_stripe_signature_validation_rejects_invalid(session_factory, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.webhooks.AsyncSessionFactory", session_factory)

    async def bad_verify(*args, **kwargs):
        raise RuntimeError("bad signature")

    monkeypatch.setattr("src.api.routes.webhooks.StripeClient.verify_webhook_event", bad_verify)

    client = TestClient(app)
    response = client.post("/webhooks/stripe", content=b"{}", headers={"stripe-signature": "bad"})
    assert response.status_code == 400


def test_checkout_completed_publishes_payment_event(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.webhooks.AsyncSessionFactory", session_factory)

    fake_redis = FakeRedis()
    monkeypatch.setattr("src.api.routes.webhooks.redis.from_url", lambda *args, **kwargs: fake_redis)

    async def verify(self, payload, signature):
        return {
            "id": "evt_123",
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "metadata": {"business_id": "00000000-0000-0000-0000-000000000123"},
                    "subscription": "sub_123",
                    "customer": "cus_123",
                }
            },
        }

    monkeypatch.setattr("src.api.routes.webhooks.StripeClient.verify_webhook_event", verify)

    client = TestClient(app)
    response = client.post("/webhooks/stripe", content=b"{}", headers={"stripe-signature": "ok"})
    assert response.status_code == 200
    assert fake_redis.messages


def test_twilio_webhook_creates_inbound_message(session_factory, session, monkeypatch) -> None:
    monkeypatch.setattr("src.api.routes.webhooks.AsyncSessionFactory", session_factory)

    business = Business(
        business_name="Biz",
        status=BusinessStatus.CONTACTED,
        phone="+15125550123",
    )

    import asyncio

    asyncio.get_event_loop().run_until_complete(session.merge(business))
    asyncio.get_event_loop().run_until_complete(session.commit())

    fake_redis = FakeRedis()
    monkeypatch.setattr("src.api.routes.webhooks.redis.from_url", lambda *args, **kwargs: fake_redis)

    client = TestClient(app)
    response = client.post(
        "/webhooks/twilio",
        data={"From": "+15125550123", "Body": "Interested", "MessageSid": "SM123"},
    )
    assert response.status_code == 200

    async def _check() -> int:
        async with session_factory() as check:
            result = await check.execute(
                __import__("sqlalchemy").select(ConversationMessage).where(
                    ConversationMessage.direction == MessageDirection.INBOUND
                )
            )
            return len(list(result.scalars().all()))

    assert asyncio.get_event_loop().run_until_complete(_check()) == 1


def test_twilio_webhook_rejects_invalid_signature_when_enabled(
    session_factory, session, monkeypatch
) -> None:
    monkeypatch.setattr("src.api.routes.webhooks.AsyncSessionFactory", session_factory)
    monkeypatch.setattr(settings, "TWILIO_VALIDATE_WEBHOOK_SIGNATURE", True)
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "token_123")

    business = Business(
        business_name="Biz",
        status=BusinessStatus.CONTACTED,
        phone="+15125550123",
    )

    import asyncio

    asyncio.get_event_loop().run_until_complete(session.merge(business))
    asyncio.get_event_loop().run_until_complete(session.commit())

    client = TestClient(app)
    response = client.post(
        "/webhooks/twilio",
        data={"From": "+15125550123", "Body": "Interested", "MessageSid": "SM123"},
        headers={"x-twilio-signature": "invalid"},
    )
    assert response.status_code == 403
