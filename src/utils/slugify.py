"""Slug conversion utility."""

from __future__ import annotations

import re
import unicodedata

_slug_regex = re.compile(r"[^a-z0-9\s-]")
_space_regex = re.compile(r"[-\s]+")


def slugify(text: str, max_length: int = 60) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = _slug_regex.sub("", ascii_text.lower())
    collapsed = _space_regex.sub("-", cleaned).strip("-")
    if not collapsed:
        return "business"
    return collapsed[:max_length].rstrip("-")
