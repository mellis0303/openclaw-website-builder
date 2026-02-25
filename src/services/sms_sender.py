"""Twilio SMS delivery client."""

from __future__ import annotations

import logging
from base64 import b64encode
from typing import Optional

import httpx

from src.config import settings

logger = logging.getLogger(__name__)


class SMSSender:
    def __init__(self, client: Optional[httpx.AsyncClient] = None):
        self._client = client or httpx.AsyncClient(timeout=20)
        self._owned_client = client is None

    async def aclose(self) -> None:
        if self._owned_client:
            await self._client.aclose()

    async def send(self, to_number: str, body: str) -> str:
        if not settings.TWILIO_ACCOUNT_SID or not settings.TWILIO_AUTH_TOKEN:
            raise RuntimeError("Twilio credentials are required for SMS sending")
        if not settings.TWILIO_FROM_NUMBER:
            raise RuntimeError("TWILIO_FROM_NUMBER is required for SMS sending")

        auth_token = b64encode(
            f"{settings.TWILIO_ACCOUNT_SID}:{settings.TWILIO_AUTH_TOKEN}".encode("utf-8")
        ).decode("utf-8")
        response = await self._client.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_ACCOUNT_SID}/Messages.json",
            headers={"Authorization": f"Basic {auth_token}"},
            data={"To": to_number, "From": settings.TWILIO_FROM_NUMBER, "Body": body},
        )
        response.raise_for_status()
        data = response.json()
        sid = data.get("sid")
        if not sid:
            raise RuntimeError(f"Twilio did not return message SID: {data}")

        logger.info("SMS sent to %s: %s", to_number, sid)
        return str(sid)
