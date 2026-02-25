"""Shared agent runtime primitives."""

from __future__ import annotations

import asyncio
import logging
import signal
import time
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Optional
from uuid import UUID

import redis.asyncio as redis
from redis.asyncio.client import PubSub
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.database import AsyncSessionFactory
from src.models.agent_log import AgentLog
from src.models.business import Business, BusinessStatus
from src.utils.async_close import close_maybe_async

logger = logging.getLogger(__name__)


class BaseAgent(ABC):
    def __init__(self) -> None:
        self._shutdown = False
        self._redis: Optional[redis.Redis] = None
        self._pubsub: Optional[PubSub] = None
        self._setup_signal_handlers()

    @property
    @abstractmethod
    def agent_name(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def target_status(self) -> Optional[BusinessStatus]:
        raise NotImplementedError

    @property
    @abstractmethod
    def interval_minutes(self) -> int:
        raise NotImplementedError

    @abstractmethod
    async def run_cycle(self) -> None:
        raise NotImplementedError

    async def start(self) -> None:
        logger.info("[%s] starting interval=%sm", self.agent_name, self.interval_minutes)
        self._redis = redis.from_url(settings.REDIS_URL, decode_responses=True)
        try:
            while not self._shutdown:
                started = time.monotonic()
                try:
                    await self.run_cycle()
                    await self._log_action(
                        action="cycle_completed",
                        status="success",
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.exception("[%s] cycle error: %s", self.agent_name, exc)
                    await self._log_action(
                        action="cycle_error",
                        status="failure",
                        error_message=str(exc),
                    )

                elapsed = time.monotonic() - started
                sleep_seconds = max(0, int(self.interval_minutes * 60 - elapsed))
                if sleep_seconds > 0 and not self._shutdown:
                    await asyncio.sleep(sleep_seconds)
        finally:
            await self.close()
            logger.info("[%s] stopped", self.agent_name)

    async def close(self) -> None:
        if self._pubsub is not None:
            await close_maybe_async(self._pubsub, "aclose", "close")
            self._pubsub = None
        if self._redis is not None:
            await close_maybe_async(self._redis, "aclose", "close")
            self._redis = None

    async def subscribe(self, channel: str) -> PubSub:
        if not self._redis:
            raise RuntimeError("Redis client is not initialized")
        if self._pubsub is None:
            self._pubsub = self._redis.pubsub()
        await self._pubsub.subscribe(channel)
        return self._pubsub

    async def read_messages(self, timeout: float = 0.1) -> list[dict[str, object]]:
        if self._pubsub is None:
            return []
        messages: list[dict[str, object]] = []
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            msg = await self._pubsub.get_message(ignore_subscribe_messages=True, timeout=0)
            if not msg:
                await asyncio.sleep(0.01)
                continue
            messages.append(msg)
        return messages

    async def get_pending_businesses(
        self,
        session: AsyncSession,
        limit: int = 10,
        order_by_created: bool = True,
    ) -> list[Business]:
        if self.target_status is None:
            return []

        query = (
            select(Business)
            .where(Business.status == self.target_status)
            .where(Business.do_not_contact.is_(False))
            .limit(limit)
        )
        if order_by_created:
            query = query.order_by(Business.created_at.asc())

        result = await session.execute(query)
        return list(result.scalars().all())

    async def transition_business(
        self,
        session: AsyncSession,
        business: Business,
        new_status: BusinessStatus,
        note: Optional[str] = None,
    ) -> None:
        previous_status = business.status
        business.transition_to(new_status)

        if note:
            notes = list(business.agent_notes or [])
            notes.append(
                {
                    "agent": self.agent_name,
                    "note": note,
                    "at": datetime.now(UTC).isoformat(),
                }
            )
            business.agent_notes = notes

        await session.flush()

        await self._log_action(
            action=f"transition_{new_status.value}",
            status="success",
            business_id=business.id,
            details={"from": previous_status.value, "to": new_status.value, "note": note},
            session=session,
        )

    async def publish_event(self, channel: str, payload: str) -> None:
        if not self._redis:
            raise RuntimeError("Redis client is not initialized")
        await self._redis.publish(channel, payload)

    async def _log_action(
        self,
        action: str,
        status: str = "success",
        business_id: Optional[UUID] = None,
        details: Optional[dict[str, object]] = None,
        error_message: Optional[str] = None,
        duration_ms: Optional[int] = None,
        session: Optional[AsyncSession] = None,
    ) -> None:
        entry = AgentLog(
            agent_name=self.agent_name,
            action=action,
            business_id=business_id,
            status=status,
            details=details or {},
            error_message=error_message,
            duration_ms=duration_ms,
        )
        if session is not None:
            session.add(entry)
            return

        async with AsyncSessionFactory() as log_session:
            log_session.add(entry)
            await log_session.commit()

    def _setup_signal_handlers(self) -> None:
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, self._handle_shutdown)
            except (ValueError, OSError):
                continue

    def _handle_shutdown(self, signum: int, _frame: object) -> None:
        logger.info("[%s] received signal %s", self.agent_name, signum)
        self._shutdown = True
