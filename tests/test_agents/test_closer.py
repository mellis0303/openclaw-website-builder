"""Closer agent tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from src.agents.closer import CloserAgent
from src.models.business import Business, BusinessStatus, OutreachChannel
from src.models.conversation import (
    ConversationMessage,
    MessageChannel,
    MessageDirection,
    ReplyClassification,
)


@pytest.mark.asyncio
async def test_closer_handles_not_interested(session_factory, session, monkeypatch) -> None:
    business = Business(
        business_name="Bright Electric",
        status=BusinessStatus.CONTACTED,
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
        outreach_channel=OutreachChannel.EMAIL,
    )
    session.add(business)
    await session.flush()
    inbound = ConversationMessage(
        business_id=business.id,
        direction=MessageDirection.INBOUND,
        channel=MessageChannel.EMAIL,
        body="No thanks",
        sequence_number=2,
    )
    session.add(inbound)
    await session.commit()

    agent = CloserAgent()
    monkeypatch.setattr(agent, "_classify_reply", AsyncMock(return_value=ReplyClassification.NOT_INTERESTED))
    monkeypatch.setattr(agent, "_generate_graceful_exit", AsyncMock(return_value="Thanks for your time"))
    monkeypatch.setattr(agent, "_send_response", AsyncMock())

    await agent._process_reply(session, inbound)
    await session.commit()

    result = await session.execute(select(Business).where(Business.id == business.id))
    updated = result.scalar_one()
    assert updated.status == BusinessStatus.CLOSED_LOST


@pytest.mark.asyncio
async def test_closer_unsubscribe_sets_do_not_contact(session_factory, session, monkeypatch) -> None:
    business = Business(
        business_name="Top Clean",
        status=BusinessStatus.CONTACTED,
        city="Austin",
        state="TX",
        owner_email="owner@example.com",
        outreach_channel=OutreachChannel.EMAIL,
    )
    session.add(business)
    await session.flush()
    inbound = ConversationMessage(
        business_id=business.id,
        direction=MessageDirection.INBOUND,
        channel=MessageChannel.EMAIL,
        body="Stop messaging me",
        sequence_number=2,
    )
    session.add(inbound)
    await session.commit()

    agent = CloserAgent()
    monkeypatch.setattr(agent, "_classify_reply", AsyncMock(return_value=ReplyClassification.UNSUBSCRIBE))

    await agent._process_reply(session, inbound)
    await session.commit()

    result = await session.execute(select(Business).where(Business.id == business.id))
    updated = result.scalar_one()
    assert updated.do_not_contact is True
    assert updated.status == BusinessStatus.CLOSED_LOST
