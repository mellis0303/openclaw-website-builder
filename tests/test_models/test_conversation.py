"""Conversation model tests."""

from __future__ import annotations

from src.models.conversation import MessageChannel, MessageDirection, ReplyClassification


def test_conversation_enums() -> None:
    assert MessageDirection.OUTBOUND.value == "outbound"
    assert MessageChannel.EMAIL.value == "email"
    assert ReplyClassification.OBJECTION.value == "objection"
