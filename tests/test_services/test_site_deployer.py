"""Site deployer tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from src.config import settings
from src.services.site_deployer import SiteDeployer


@pytest.mark.asyncio
async def test_site_deployer_returns_pages_url_by_default(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "index.html").write_text("<html>Hello</html>", encoding="utf-8")

    deployer = SiteDeployer()
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "https://api.cloudflare.com"),
        json={
            "success": True,
            "result": {"id": "dep_123", "url": "https://hash.project.pages.dev"},
        },
    )
    monkeypatch.setattr(deployer._client, "post", AsyncMock(return_value=response))

    result = await deployer.deploy(str(tmp_path), "demo-slug")
    assert result["deployment_id"] == "dep_123"
    assert result["cloudflare_url"] == "https://hash.project.pages.dev"
    assert result["url"] == "https://hash.project.pages.dev"
    assert result["custom_url"] == ""


@pytest.mark.asyncio
async def test_site_deployer_uses_custom_domain_when_configured(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "index.html").write_text("<html>Hello</html>", encoding="utf-8")
    settings.DEMO_SITE_PREVIEW_DOMAIN = "previews.example.com"
    settings.DEMO_SITE_USE_CUSTOM_DOMAIN = False

    deployer = SiteDeployer()
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "https://api.cloudflare.com"),
        json={
            "success": True,
            "result": {"id": "dep_456", "url": "https://hash.project.pages.dev"},
        },
    )
    monkeypatch.setattr(deployer._client, "post", AsyncMock(return_value=response))

    result = await deployer.deploy(str(tmp_path), "demo-slug")
    assert result["deployment_id"] == "dep_456"
    assert result["cloudflare_url"] == "https://hash.project.pages.dev"
    assert result["custom_url"] == "https://preview-demo-slug.previews.example.com"
    assert result["url"] == "https://hash.project.pages.dev"


@pytest.mark.asyncio
async def test_site_deployer_uses_custom_domain_when_enabled(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "index.html").write_text("<html>Hello</html>", encoding="utf-8")
    settings.DEMO_SITE_PREVIEW_DOMAIN = "previews.example.com"
    settings.DEMO_SITE_USE_CUSTOM_DOMAIN = True

    deployer = SiteDeployer()
    response = httpx.Response(
        200,
        request=httpx.Request("POST", "https://api.cloudflare.com"),
        json={
            "success": True,
            "result": {"id": "dep_789", "url": "https://hash.project.pages.dev"},
        },
    )
    monkeypatch.setattr(deployer._client, "post", AsyncMock(return_value=response))

    result = await deployer.deploy(str(tmp_path), "demo-slug")
    assert result["deployment_id"] == "dep_789"
    assert result["cloudflare_url"] == "https://hash.project.pages.dev"
    assert result["custom_url"] == "https://preview-demo-slug.previews.example.com"
    assert result["url"] == "https://preview-demo-slug.previews.example.com"
