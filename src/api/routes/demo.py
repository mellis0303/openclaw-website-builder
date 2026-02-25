"""Public demo-site rendering routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from sqlalchemy import select

from src.database import AsyncSessionFactory
from src.models.demo_site import DemoSite

router = APIRouter(tags=["demo"])


@router.get("/demo/{slug}", include_in_schema=False)
async def get_demo_site(slug: str) -> Response:
    async with AsyncSessionFactory() as session:
        result = await session.execute(
            select(DemoSite)
            .where(DemoSite.slug == slug)
            .order_by(DemoSite.created_at.desc())
            .limit(1)
        )
        demo = result.scalar_one_or_none()

    if demo is None or not demo.html_content:
        raise HTTPException(status_code=404, detail="Demo site not found")

    # Some generated pages can contain invalid surrogate code points from model output.
    # Serve bytes with replacement so preview links never 500 due to encoding errors.
    html_bytes = demo.html_content.encode("utf-8", errors="replace")
    return Response(
        content=html_bytes,
        media_type="text/html",
        headers={"Cache-Control": "public, max-age=300"},
    )
