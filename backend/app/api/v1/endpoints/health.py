"""Liveness and readiness probes.

- `/health`       — liveness, no external deps
- `/health/ready` — readiness, verifies DB connectivity
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app import __version__
from app.core.config import get_settings
from app.core.database import get_db
from app.core.logging import get_logger

router = APIRouter()
settings = get_settings()
log = get_logger(__name__)


@router.get("/health", status_code=status.HTTP_200_OK)
async def health() -> dict[str, str]:
    """Liveness probe — always cheap, does not touch external services."""
    return {
        "status": "ok",
        "version": __version__,
        "environment": settings.app_env,
    }


@router.get("/health/ready", status_code=status.HTTP_200_OK)
async def readiness(
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Readiness probe — verifies database connectivity."""
    try:
        await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        # asyncpg raises a bare OSError when the connection cannot be opened.
        log.warning("health.database_unavailable", exc_info=True)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "database": "unavailable"}
    return {"status": "ready", "database": "ok"}
