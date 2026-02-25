"""Email sender tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest

from src.services.email_sender import EmailSender


@pytest.mark.asyncio
async def test_email_sender_returns_message_id(monkeypatch) -> None:
    sender = EmailSender()
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "https://api.resend.com/emails"),
        json={"id": "msg_123"},
    )
    monkeypatch.setattr(sender._client, "post", AsyncMock(return_value=response))

    message_id = await sender.send("owner@example.com", "Subject", "<p>Body</p>")
    assert message_id == "msg_123"
