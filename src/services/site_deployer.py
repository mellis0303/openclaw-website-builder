"""Cloudflare Pages direct deployment service."""

from __future__ import annotations

import hashlib
import json
import logging
import mimetypes
from pathlib import Path
from typing import Any

import httpx

from src.config import settings

logger = logging.getLogger(__name__)


class SiteDeployer:
    def __init__(self, client: httpx.AsyncClient | None = None):
        if not settings.CLOUDFLARE_API_TOKEN or not settings.CLOUDFLARE_ACCOUNT_ID:
            raise RuntimeError(
                "Cloudflare credentials are required: CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID"
            )
        self._client = client or httpx.AsyncClient(timeout=90)
        self._owned_client = client is None

    async def aclose(self) -> None:
        if self._owned_client:
            await self._client.aclose()

    @property
    def _deploy_url(self) -> str:
        return (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{settings.CLOUDFLARE_ACCOUNT_ID}/pages/projects/"
            f"{settings.CLOUDFLARE_PROJECT_NAME}/deployments"
        )

    async def deploy(self, source_dir: str, site_slug: str) -> dict[str, str]:
        source_path = Path(source_dir)
        if not source_path.exists() or not source_path.is_dir():
            raise ValueError(f"source_dir does not exist or is not a directory: {source_dir}")

        files: list[tuple[str, tuple[str, bytes, str]]] = []
        manifest: dict[str, str] = {}
        for file_path in source_path.rglob("*"):
            if file_path.is_dir():
                continue
            rel_path = str(file_path.relative_to(source_path))
            content = file_path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            manifest[rel_path] = digest
            mime = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            files.append(("file", (rel_path, content, mime)))

        if not files:
            raise RuntimeError("No files found to deploy")

        headers = {
            "Authorization": f"Bearer {settings.CLOUDFLARE_API_TOKEN}",
        }

        data = {
            "branch": f"preview-{site_slug}",
            "commit_hash": manifest.get("index.html", "manual"),
            "commit_message": f"OpenClaw preview deploy for {site_slug}",
            "manifest": json.dumps(manifest, separators=(",", ":")),
        }

        resp = await self._client.post(self._deploy_url, headers=headers, data=data, files=files)
        resp.raise_for_status()
        payload = resp.json()

        if not payload.get("success"):
            raise RuntimeError(f"Cloudflare deployment failed: {payload}")

        result = payload.get("result", {})
        deployment_id = str(result.get("id", ""))
        pages_url = str(result.get("url", ""))
        if not pages_url:
            raise RuntimeError(f"Cloudflare deployment missing URL: {payload}")

        custom_url = ""
        public_url = pages_url
        if settings.DEMO_SITE_PREVIEW_DOMAIN:
            custom_url = f"https://preview-{site_slug}.{settings.DEMO_SITE_PREVIEW_DOMAIN}"
            if settings.DEMO_SITE_USE_CUSTOM_DOMAIN:
                public_url = custom_url

        logger.info("Cloudflare deployed %s to %s", site_slug, pages_url)
        return {
            "deployment_id": deployment_id,
            "cloudflare_url": pages_url,
            "custom_url": custom_url,
            "url": public_url,
        }

    async def delete_deployment(self, deployment_id: str) -> None:
        url = f"{self._deploy_url}/{deployment_id}"
        resp = await self._client.delete(
            url,
            headers={"Authorization": f"Bearer {settings.CLOUDFLARE_API_TOKEN}"},
        )
        resp.raise_for_status()

    async def list_deployments(self, per_page: int = 20) -> list[dict[str, Any]]:
        resp = await self._client.get(
            self._deploy_url,
            params={"per_page": per_page},
            headers={"Authorization": f"Bearer {settings.CLOUDFLARE_API_TOKEN}"},
        )
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("success"):
            raise RuntimeError(f"Failed to fetch deployments: {payload}")
        return list(payload.get("result", []))
