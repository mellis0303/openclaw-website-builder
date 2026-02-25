"""Custom middleware helpers."""

from __future__ import annotations

import logging
import time
import uuid

from fastapi import FastAPI, Request, Response

logger = logging.getLogger(__name__)


def install_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(request: Request, call_next):  # type: ignore[override]
        request_id = request.headers.get("x-request-id", uuid.uuid4().hex)
        started = time.monotonic()
        response: Response = await call_next(request)
        elapsed_ms = int((time.monotonic() - started) * 1000)

        response.headers["x-request-id"] = request_id
        response.headers["x-content-type-options"] = "nosniff"
        # Demo pages are intentionally embeddable in the dashboard preview pane.
        if request.url.path.startswith("/demo/"):
            if "x-frame-options" in response.headers:
                del response.headers["x-frame-options"]
        else:
            response.headers["x-frame-options"] = "DENY"
        response.headers["referrer-policy"] = "strict-origin-when-cross-origin"

        logger.info(
            "%s %s -> %s (%sms)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response
