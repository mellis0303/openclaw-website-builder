"""Compatibility helper for objects that may expose close/aclose variants."""

from __future__ import annotations

import inspect
from typing import Any


async def close_maybe_async(obj: Any, *method_names: str) -> None:
    for method_name in method_names:
        method = getattr(obj, method_name, None)
        if method is None:
            continue
        result = method()
        if inspect.isawaitable(result):
            await result
        return
