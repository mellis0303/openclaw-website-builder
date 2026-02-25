"""Input sanitization helpers for untrusted payloads."""

from __future__ import annotations

import html
import re

CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def sanitize_text(value: str, max_length: int = 5000) -> str:
    stripped = CONTROL_CHAR_PATTERN.sub("", value).strip()
    escaped = html.escape(stripped, quote=False)
    return escaped[:max_length]


def normalize_phone(value: str) -> str:
    digits = re.sub(r"[^0-9+]", "", value)
    if digits.startswith("00"):
        digits = f"+{digits[2:]}"
    return digits[:20]
