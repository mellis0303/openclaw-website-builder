"""Health and readiness routes."""

from __future__ import annotations

from fastapi import APIRouter

from src.config import settings
from src.database import db_healthcheck

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "environment": settings.ENVIRONMENT}


@router.get("/ready")
async def readiness_check() -> dict[str, str]:
    await db_healthcheck()
    return {"status": "ready"}
