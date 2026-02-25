"""Playwright screenshot capture service."""

from __future__ import annotations

import logging
from pathlib import Path

from playwright.async_api import async_playwright

logger = logging.getLogger(__name__)

SCREENSHOTS_DIR = Path("/tmp/openclaw-screenshots")


class ScreenshotService:
    async def capture(
        self,
        url: str,
        output_filename: str,
        width: int = 1280,
        height: int = 800,
        full_page: bool = False,
    ) -> str:
        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        output_path = SCREENSHOTS_DIR / output_filename

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            context = await browser.new_context(viewport={"width": width, "height": height})
            page = await context.new_page()
            try:
                await page.goto(url, wait_until="networkidle", timeout=45_000)
                await page.screenshot(path=str(output_path), full_page=full_page, type="png")
            finally:
                await context.close()
                await browser.close()

        logger.info("Saved screenshot %s", output_path)
        return str(output_path)
