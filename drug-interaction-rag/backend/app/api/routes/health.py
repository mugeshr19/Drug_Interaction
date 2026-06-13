"""GET /api/v1/health — deep health check with per-service status."""

from __future__ import annotations

import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.models.schemas import HealthResponse, ServiceStatus
from app.utils.logger import get_logger

router = APIRouter()
logger = get_logger(__name__)


async def _check_redis() -> ServiceStatus:
    t = time.monotonic()
    try:
        from app.utils.cache import get_redis
        redis = await get_redis()
        await redis.ping()
        return ServiceStatus(status="ok", latency_ms=int((time.monotonic() - t) * 1000))
    except Exception as exc:
        return ServiceStatus(status="down", latency_ms=int((time.monotonic() - t) * 1000), detail=str(exc))


async def _check_db() -> ServiceStatus:
    t = time.monotonic()
    try:
        from sqlalchemy import text
        from app.utils.db import engine
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return ServiceStatus(status="ok", latency_ms=int((time.monotonic() - t) * 1000))
    except Exception as exc:
        return ServiceStatus(status="down", latency_ms=int((time.monotonic() - t) * 1000), detail=str(exc))


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
    response_description="Service status for all downstream dependencies",
    tags=["ops"],
)
async def health_check():
    """
    Returns the liveness status of the API and each downstream service.

    - ``ok``      — all services healthy
    - ``degraded``— API is up but one or more dependencies are unavailable

    Use this endpoint for load-balancer health probes and monitoring dashboards.
    """
    from app.config import settings

    redis_status = await _check_redis()
    db_status    = await _check_db()

    services = {"redis": redis_status, "database": db_status}
    overall = "ok" if all(s.status == "ok" for s in services.values()) else "degraded"

    body = HealthResponse(
        status=overall,
        version="1.0.0",
        services=services,
    )

    status_code = 200 if overall == "ok" else 207   # 207 Multi-Status for degraded
    return JSONResponse(content=body.model_dump(), status_code=status_code)
