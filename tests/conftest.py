"""Shared pytest fixtures."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.config import settings
from src.database import Base


@pytest.fixture(scope="session")
def event_loop() -> Iterator[asyncio.AbstractEventLoop]:
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
async def test_engine() -> AsyncIterator:
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
def session_factory(test_engine):
    return async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture
async def session(session_factory) -> AsyncIterator[AsyncSession]:
    async with session_factory() as db:
        yield db
        await db.rollback()


@pytest.fixture(autouse=True)
def configure_test_settings() -> None:
    settings.ENVIRONMENT = "test"
    settings.ADMIN_API_KEY = "test-admin-token"
    settings.ANTHROPIC_API_KEY = "test-anthropic"
    settings.GOOGLE_MAPS_API_KEY = "test-google"
    settings.HUNTER_API_KEY = "test-hunter"
    settings.APOLLO_API_KEY = "test-apollo"
    settings.RESEND_API_KEY = "test-resend"
    settings.TWILIO_ACCOUNT_SID = "test-twilio-sid"
    settings.TWILIO_AUTH_TOKEN = "test-twilio-token"
    settings.TWILIO_FROM_NUMBER = "+15551234567"
    settings.TWILIO_VALIDATE_WEBHOOK_SIGNATURE = False
    settings.STRIPE_SECRET_KEY = "sk_test_123"
    settings.STRIPE_WEBHOOK_SECRET = "whsec_test"
    settings.STRIPE_PRICE_ID = "price_test"
    settings.STRIPE_ONE_TIME_PRICE_ID = ""
    settings.STRIPE_SETUP_PRICE_ID = ""
    settings.CLOUDFLARE_API_TOKEN = "cf-token"
    settings.CLOUDFLARE_ACCOUNT_ID = "cf-account"
    settings.DEMO_SITE_PREVIEW_DOMAIN = ""
    settings.DEMO_SITE_USE_CUSTOM_DOMAIN = False
    settings.DEMO_SITE_BASE_URL = "http://localhost:8000"
    settings.CORS_ALLOW_PAGES_PREVIEWS = True
    settings.SCOUT_TARGETS_PER_CYCLE = 1
    settings.BUILDER_MIN_QUALITY_SCORE = 72
    settings.MONTHLY_PRICE_DOLLARS = 100.00
    settings.ONE_TIME_PRICE_DOLLARS = 500.00


@pytest.fixture
def mock_llm() -> Iterator:
    with patch("src.services.llm.LLMService") as mock:
        mock.generate = AsyncMock(return_value="Generated text")
        mock.classify = AsyncMock(return_value="interested")
        mock.generate_json = AsyncMock(
            return_value={
                "tagline": "Built Right",
                "about": "Trusted local service provider.",
                "services": [{"title": "Service", "description": "Done well."}],
                "cta": "Call Now",
            }
        )
        yield mock


@pytest_asyncio.fixture(autouse=True)
async def clean_database(session_factory) -> AsyncIterator[None]:
    async with session_factory() as db:
        for table in reversed(Base.metadata.sorted_tables):
            await db.execute(table.delete())
        await db.commit()
    yield
