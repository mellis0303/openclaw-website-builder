"""Stripe client tests."""

from __future__ import annotations

import pytest

from src.config import settings
from src.services.stripe_client import StripeClient


@pytest.mark.asyncio
async def test_stripe_client_create_payment_link(monkeypatch) -> None:
    client = StripeClient()
    settings.STRIPE_SETUP_PRICE_ID = ""
    captured: dict[str, object] = {}

    class FakePaymentLink:
        url = "https://buy.stripe.com/test"

    def _create(**kwargs):
        captured.update(kwargs)
        return FakePaymentLink()

    monkeypatch.setattr("stripe.PaymentLink.create", _create)

    link = await client.create_payment_link("biz_1", "Biz", "price_1")
    assert link == "https://buy.stripe.com/test"
    assert captured["line_items"] == [{"price": "price_1", "quantity": 1}]


@pytest.mark.asyncio
async def test_stripe_client_create_payment_link_includes_setup_fee(monkeypatch) -> None:
    client = StripeClient()
    settings.STRIPE_SETUP_PRICE_ID = "price_setup"
    captured: dict[str, object] = {}

    class FakePaymentLink:
        url = "https://buy.stripe.com/test2"

    def _create(**kwargs):
        captured.update(kwargs)
        return FakePaymentLink()

    monkeypatch.setattr("stripe.PaymentLink.create", _create)

    link = await client.create_payment_link("biz_2", "Biz 2", "price_monthly")
    assert link == "https://buy.stripe.com/test2"
    assert captured["line_items"] == [
        {"price": "price_setup", "quantity": 1},
        {"price": "price_monthly", "quantity": 1},
    ]


@pytest.mark.asyncio
async def test_stripe_client_create_one_time_payment_link(monkeypatch) -> None:
    client = StripeClient()
    settings.STRIPE_ONE_TIME_PRICE_ID = "price_onetime"
    captured: dict[str, object] = {}

    class FakePaymentLink:
        url = "https://buy.stripe.com/onetime"

    def _create(**kwargs):
        captured.update(kwargs)
        return FakePaymentLink()

    monkeypatch.setattr("stripe.PaymentLink.create", _create)

    link = await client.create_one_time_payment_link("biz_3", "Biz 3")
    assert link == "https://buy.stripe.com/onetime"
    assert captured["line_items"] == [{"price": "price_onetime", "quantity": 1}]
    assert captured["metadata"]["purchase_type"] == "one_time"
