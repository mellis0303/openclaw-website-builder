"""LLM service utility tests."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from src.services.llm import LLMService


@pytest.mark.asyncio
async def test_generate_json_parses_fenced_json(monkeypatch) -> None:
    monkeypatch.setattr(LLMService, "generate", AsyncMock(return_value="```json\n{\"ok\": true}\n```"))

    result = await LLMService.generate_json(prompt="x")
    assert result == {"ok": True}
