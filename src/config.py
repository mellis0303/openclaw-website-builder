"""Application settings and environment validation."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = Field(
        default="postgresql://openclaw:openclaw_dev@localhost:5432/openclaw",
        description="PostgreSQL connection string",
    )
    DATABASE_POOL_SIZE: int = 20
    DATABASE_MAX_OVERFLOW: int = 10

    # Redis
    REDIS_URL: str = Field(default="redis://localhost:6379/0", description="Redis connection string")

    # Anthropic
    ANTHROPIC_API_KEY: str = ""
    LLM_MODEL_GENERATION: str = "claude-sonnet-4-5-20250929"
    LLM_MODEL_CLASSIFICATION: str = "claude-haiku-4-5-20251001"
    LLM_MAX_RETRIES: int = 3
    LLM_TIMEOUT_SECONDS: int = 30

    # Google Maps
    GOOGLE_MAPS_API_KEY: str = ""
    GOOGLE_MAPS_DAILY_QUOTA: int = 28500

    # Contact Finding
    HUNTER_API_KEY: str = ""
    APOLLO_API_KEY: str = ""

    # Email (Resend)
    RESEND_API_KEY: str = ""
    EMAIL_FROM_ADDRESS: str = "hello@openclaw.site"
    EMAIL_FROM_NAME: str = "OpenClaw"
    EMAIL_DAILY_LIMIT: int = 100

    # SMS (Twilio)
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM_NUMBER: str = ""
    TWILIO_VALIDATE_WEBHOOK_SIGNATURE: bool = False

    # Stripe
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    STRIPE_PRICE_ID: str = Field(default="", description="Price ID for monthly subscription")
    STRIPE_ONE_TIME_PRICE_ID: str = Field(
        default="",
        description="Optional one-time purchase Price ID for full site buyout",
    )
    STRIPE_SETUP_PRICE_ID: str = Field(default="", description="Price ID for one-time setup fee (optional)")

    # Cloudflare Pages
    CLOUDFLARE_API_TOKEN: str = ""
    CLOUDFLARE_ACCOUNT_ID: str = ""
    CLOUDFLARE_PROJECT_NAME: str = "openclaw-demos"
    DEMO_SITE_PREVIEW_DOMAIN: str = Field(
        default="",
        description=(
            "Optional custom preview base domain for demo sites, e.g. previews.example.com. "
            "If unset, Cloudflare pages.dev deployment URLs are used."
        ),
    )
    DEMO_SITE_USE_CUSTOM_DOMAIN: bool = Field(
        default=False,
        description=(
            "If true, outreach demo links prefer DEMO_SITE_PREVIEW_DOMAIN URLs. "
            "Defaults to false to avoid broken links when custom preview DNS is not fully configured."
        ),
    )
    DEMO_SITE_BASE_URL: str = Field(
        default="http://localhost:8000",
        description=(
            "Public base URL used in outreach links for hosted demo pages. "
            "Examples: https://api.openclaw.fueki-tech.com"
        ),
    )

    # Application
    BASE_DOMAIN: str = "openclaw.site"
    CORS_ALLOWED_ORIGINS: str = ""
    CORS_ALLOWED_ORIGIN_REGEX: str = ""
    CORS_ALLOW_PAGES_PREVIEWS: bool = True
    ADMIN_API_KEY: str = "change-me"
    ENVIRONMENT: Literal["development", "staging", "production", "test"] = "development"
    LOG_LEVEL: str = "INFO"
    SENTRY_DSN: str = ""

    # Agent Scheduling
    SCOUT_INTERVAL_MINUTES: int = 30
    SCOUT_TARGETS_PER_CYCLE: int = 1
    INTEL_INTERVAL_MINUTES: int = 5
    BUILDER_INTERVAL_MINUTES: int = 5
    OUTREACH_INTERVAL_MINUTES: int = 15
    CLOSER_INTERVAL_MINUTES: int = 5
    PAYMENTS_INTERVAL_MINUTES: int = 5

    # Business Rules
    MAX_OUTREACH_ATTEMPTS: int = 4
    FOLLOWUP_DAY_1: int = 3
    FOLLOWUP_DAY_2: int = 7
    FOLLOWUP_DAY_FINAL: int = 14
    ARCHIVE_AFTER_DAYS: int = 21
    DEMO_SITE_TTL_DAYS: int = 30
    MAX_CONVERSATION_TURNS: int = 10
    MONTHLY_PRICE_DOLLARS: float = 100.00
    ONE_TIME_PRICE_DOLLARS: float = 500.00
    BUILDER_MIN_QUALITY_SCORE: int = 72
    BUILDER_MIN_RENDER_SCORE: int = 72

    # Outreach Hours (business local time)
    OUTREACH_START_HOUR: int = 9
    OUTREACH_END_HOUR: int = 17

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def cors_allowed_origins(self) -> list[str]:
        entries = self._cors_entries
        explicit_origins = [entry for entry in entries if "*" not in entry]
        if explicit_origins:
            return explicit_origins

        if self.ENVIRONMENT in {"development", "test"}:
            return ["*"]
        origins = [f"https://{self.BASE_DOMAIN}"]
        if self.CORS_ALLOW_PAGES_PREVIEWS and self.CLOUDFLARE_PROJECT_NAME:
            origins.append(f"https://{self.CLOUDFLARE_PROJECT_NAME.strip().lower()}.pages.dev")
        return origins

    @property
    def cors_allowed_origin_regex(self) -> str:
        if self.CORS_ALLOWED_ORIGIN_REGEX:
            return self.CORS_ALLOWED_ORIGIN_REGEX

        wildcard_entries = [entry for entry in self._cors_entries if "*" in entry]
        if self.CORS_ALLOW_PAGES_PREVIEWS and self.CLOUDFLARE_PROJECT_NAME:
            wildcard_entries.append(
                f"https://*.{self.CLOUDFLARE_PROJECT_NAME.strip().lower()}.pages.dev"
            )
        if not wildcard_entries:
            return ""

        patterns = []
        for entry in wildcard_entries:
            escaped = re.escape(entry).replace(r"\*", ".*")
            patterns.append(f"^{escaped}$")
        return "|".join(patterns)

    @property
    def _cors_entries(self) -> list[str]:
        if not self.CORS_ALLOWED_ORIGINS:
            return []
        return [origin.strip() for origin in self.CORS_ALLOWED_ORIGINS.split(",") if origin.strip()]

    @model_validator(mode="after")
    def validate_runtime_requirements(self) -> "Settings":
        if not self.DATABASE_URL.startswith("postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL connection string")

        if self.ENVIRONMENT == "production":
            required_nonempty = {
                "ANTHROPIC_API_KEY": self.ANTHROPIC_API_KEY,
                "GOOGLE_MAPS_API_KEY": self.GOOGLE_MAPS_API_KEY,
                "RESEND_API_KEY": self.RESEND_API_KEY,
                "STRIPE_SECRET_KEY": self.STRIPE_SECRET_KEY,
                "STRIPE_WEBHOOK_SECRET": self.STRIPE_WEBHOOK_SECRET,
                "CLOUDFLARE_API_TOKEN": self.CLOUDFLARE_API_TOKEN,
                "CLOUDFLARE_ACCOUNT_ID": self.CLOUDFLARE_ACCOUNT_ID,
                "ADMIN_API_KEY": self.ADMIN_API_KEY,
            }
            missing = [key for key, value in required_nonempty.items() if not value]
            if missing:
                raise ValueError(f"Missing required production settings: {', '.join(sorted(missing))}")
            demo_base = self.DEMO_SITE_BASE_URL.strip()
            if not demo_base:
                raise ValueError("DEMO_SITE_BASE_URL is required in production")
            parsed_demo_base = urlparse(demo_base)
            host = (parsed_demo_base.hostname or "").strip().lower()
            if parsed_demo_base.scheme != "https" or not parsed_demo_base.netloc:
                raise ValueError(
                    "DEMO_SITE_BASE_URL must be a full HTTPS origin in production, e.g. "
                    "https://api.openclaw.fueki-tech.com"
                )
            if host in {"localhost", "127.0.0.1", "::1"}:
                raise ValueError("DEMO_SITE_BASE_URL cannot point to localhost in production")
            if self.TWILIO_VALIDATE_WEBHOOK_SIGNATURE and not self.TWILIO_AUTH_TOKEN:
                raise ValueError(
                    "TWILIO_AUTH_TOKEN is required when TWILIO_VALIDATE_WEBHOOK_SIGNATURE=true"
                )
        return self


settings = Settings()
