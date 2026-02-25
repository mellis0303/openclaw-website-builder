"""Anthropic wrapper with retry, classification, and JSON parsing."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

import anthropic
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.config import settings

logger = logging.getLogger(__name__)


class LLMService:
    @staticmethod
    def _client() -> anthropic.AsyncAnthropic:
        if not settings.ANTHROPIC_API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY is required for LLM operations")
        return anthropic.AsyncAnthropic(
            api_key=settings.ANTHROPIC_API_KEY,
            timeout=settings.LLM_TIMEOUT_SECONDS,
        )

    @staticmethod
    def _extract_text(message: anthropic.types.Message) -> str:
        chunks: list[str] = []
        for block in message.content:
            text = getattr(block, "text", None)
            if text:
                chunks.append(text)
        return "\n".join(chunks).strip()

    @staticmethod
    @retry(
        stop=stop_after_attempt(settings.LLM_MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=1, max=20),
        retry=retry_if_exception_type(
            (
                anthropic.RateLimitError,
                anthropic.APIConnectionError,
                anthropic.InternalServerError,
                anthropic.APITimeoutError,
            )
        ),
        reraise=True,
    )
    async def generate(
        prompt: str,
        system: str = "",
        model: Optional[str] = None,
        max_tokens: int = 2048,
        temperature: float = 0.7,
    ) -> str:
        used_model = model or settings.LLM_MODEL_GENERATION
        client = LLMService._client()
        msg = await client.messages.create(
            model=used_model,
            max_tokens=max_tokens,
            temperature=temperature,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        response = LLMService._extract_text(msg)
        if not response:
            raise RuntimeError("LLM returned empty response")
        return response

    @staticmethod
    @retry(
        stop=stop_after_attempt(settings.LLM_MAX_RETRIES),
        wait=wait_exponential(multiplier=1, min=1, max=20),
        retry=retry_if_exception_type(
            (
                anthropic.RateLimitError,
                anthropic.APIConnectionError,
                anthropic.InternalServerError,
                anthropic.APITimeoutError,
            )
        ),
        reraise=True,
    )
    async def classify(
        prompt: str,
        system: str = "",
        model: Optional[str] = None,
        max_tokens: int = 256,
    ) -> str:
        used_model = model or settings.LLM_MODEL_CLASSIFICATION
        client = LLMService._client()
        msg = await client.messages.create(
            model=used_model,
            max_tokens=max_tokens,
            temperature=0.0,
            system=system,
            messages=[{"role": "user", "content": prompt}],
        )
        response = LLMService._extract_text(msg)
        if not response:
            raise RuntimeError("LLM returned empty classification")
        return response

    @staticmethod
    async def generate_json(
        prompt: str,
        system: str = "",
        model: Optional[str] = None,
        max_tokens: int = 2048,
    ) -> dict[str, Any]:
        strict_system = (
            f"{system}\n\n"
            "Return valid JSON only. Do not wrap it in markdown or provide any extra text."
        ).strip()
        raw = await LLMService.generate(
            prompt=prompt,
            system=strict_system,
            model=model,
            max_tokens=max_tokens,
            temperature=0.3,
        )

        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.startswith("json"):
                cleaned = cleaned[4:]
            cleaned = cleaned.strip()

        try:
            parsed = json.loads(cleaned)
            if not isinstance(parsed, dict):
                raise ValueError("Expected top-level JSON object")
            return parsed
        except json.JSONDecodeError:
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end != -1 and start < end:
                candidate = cleaned[start : end + 1]
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            logger.error("Failed JSON parse from model output: %s", raw)
            raise
