"""FastAPI application entrypoint."""

from __future__ import annotations

import logging

import sentry_sdk
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sentry_sdk.integrations.fastapi import FastApiIntegration

from src.api.middleware import install_middleware
from src.api.routes import admin, demo, health, webhooks
from src.config import settings

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)

if settings.SENTRY_DSN:
    sentry_sdk.init(
        dsn=settings.SENTRY_DSN,
        environment=settings.ENVIRONMENT,
        integrations=[FastApiIntegration()],
        traces_sample_rate=0.2 if settings.ENVIRONMENT == "production" else 1.0,
    )

app = FastAPI(
    title="OpenClaw API",
    version="1.0.0",
    docs_url="/docs" if settings.ENVIRONMENT in {"development", "test"} else None,
)

allowed_origins = settings.cors_allowed_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=settings.cors_allowed_origin_regex or None,
    allow_credentials="*" not in allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

install_middleware(app)
app.include_router(health.router)
app.include_router(demo.router)
app.include_router(webhooks.router)
app.include_router(admin.router)
