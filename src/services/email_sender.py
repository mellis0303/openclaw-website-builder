"""Resend email delivery client."""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from src.config import settings

logger = logging.getLogger(__name__)


class EmailSender:
    def __init__(self, client: Optional[httpx.AsyncClient] = None):
        self._client = client or httpx.AsyncClient(timeout=20)
        self._owned_client = client is None

    async def aclose(self) -> None:
        if self._owned_client:
            await self._client.aclose()

    async def send(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        reply_to: Optional[str] = None,
        text_body: Optional[str] = None,
    ) -> str:
        if not settings.RESEND_API_KEY:
            raise RuntimeError("RESEND_API_KEY is required for email sending")

        payload: dict[str, object] = {
            "from": f"{settings.EMAIL_FROM_NAME} <{settings.EMAIL_FROM_ADDRESS}>",
            "to": [to_email],
            "subject": subject,
            "html": html_body,
        }
        if reply_to:
            payload["reply_to"] = reply_to
        if text_body:
            payload["text"] = text_body

        response = await self._client.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        message_id = data.get("id")
        if not message_id:
            raise RuntimeError(f"Resend did not return a message id: {data}")

        logger.info("Email sent to %s: %s", to_email, message_id)
        return str(message_id)
