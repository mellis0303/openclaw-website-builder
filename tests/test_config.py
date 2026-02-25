"""Configuration behavior tests."""

from __future__ import annotations

from src.config import settings


def test_cors_wildcard_entries_generate_regex() -> None:
    settings.CORS_ALLOWED_ORIGINS = "https://openclaw-demos.pages.dev,https://*.openclaw-demos.pages.dev"
    settings.CORS_ALLOWED_ORIGIN_REGEX = ""
    settings.ENVIRONMENT = "production"
    settings.BASE_DOMAIN = "openclaw.site"

    assert settings.cors_allowed_origins == ["https://openclaw-demos.pages.dev"]
    assert "openclaw\\-demos\\.pages\\.dev" in settings.cors_allowed_origin_regex


def test_cors_pages_preview_regex_enabled_by_flag() -> None:
    settings.CORS_ALLOWED_ORIGINS = ""
    settings.CORS_ALLOWED_ORIGIN_REGEX = ""
    settings.CORS_ALLOW_PAGES_PREVIEWS = True
    settings.CLOUDFLARE_PROJECT_NAME = "openclaw-demos"
    settings.ENVIRONMENT = "production"
    settings.BASE_DOMAIN = "openclaw.site"

    regex = settings.cors_allowed_origin_regex
    origins = settings.cors_allowed_origins
    assert "https://openclaw-demos.pages.dev" in origins
    assert "https://openclaw.site" in origins
    assert "openclaw\\-demos\\.pages\\.dev" in regex
