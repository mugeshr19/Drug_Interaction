"""Drug Interaction RAG — FastAPI application entry point.

Startup sequence (lifespan)
---------------------------
1. Configure structlog (JSON in prod, pretty in dev)
2. Initialise the PostgreSQL schema (CREATE TABLE IF NOT EXISTS)
3. Warm the Redis connection pool
4. Yield (application runs)
5. Dispose DB engine on shutdown
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

from app.api.routes import drugs, health, history, interaction
from app.config import settings
from app.middleware.request_id import RequestIDMiddleware
from app.utils.logger import configure_logging, get_logger

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Rate limiter — module-level so routes can import it
# ---------------------------------------------------------------------------
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[f"{settings.rate_limit_per_minute}/minute"],
)


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ──────────────────────────────────────────────────────────
    configure_logging(log_level=settings.log_level, json_logs=settings.log_json)
    logger.info("Starting", app=settings.app_name, version="1.0.0", env="production" if not settings.debug else "development")

    # Initialise DB schema (non-fatal if PostgreSQL is down)
    try:
        from app.utils.db import init_db
        await init_db()
    except Exception as exc:
        logger.warning("Database not available at startup — interaction logging disabled", error=str(exc))

    # Warm Redis connection (non-fatal if Redis is down)
    try:
        from app.utils.cache import get_redis
        await get_redis()
        logger.info("Redis connection established", url=settings.redis_url)
    except Exception as exc:
        logger.warning("Redis not available at startup — caching disabled", error=str(exc))

    yield

    # ── Shutdown ─────────────────────────────────────────────────────────
    from app.utils.db import engine
    await engine.dispose()
    logger.info("Shutdown complete")


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Drug Interaction RAG API",
    version="1.0.0",
    summary="AI-powered drug interaction checker backed by Amazon Bedrock and a RAG pipeline.",
    description="""
## Drug Interaction Checker

Uses a **Retrieval-Augmented Generation (RAG)** pipeline to analyse drug-drug interactions:

1. Query is embedded with **Amazon Titan Embeddings v2**
2. Top-5 chunks are retrieved from **FAISS** (local) or **Amazon OpenSearch Serverless**
3. **Claude via Amazon Bedrock** generates a structured clinical response
4. Results are cached in **Redis** and logged to **PostgreSQL**

### Severity levels
| Level | Colour | Meaning |
|---|---|---|
| MAJOR | 🔴 | Life-threatening; major intervention required |
| MODERATE | 🟠 | Significant; monitor closely |
| MINOR | 🟡 | Minimally significant |
| NONE | 🟢 | No clinically meaningful interaction found |

> **Disclaimer** — This API is for informational purposes only.
> Final clinical decisions must be made by a licensed pharmacist or physician.
    """,
    openapi_tags=[
        {"name": "interaction", "description": "Drug interaction analysis via RAG"},
        {"name": "drugs",       "description": "Drug name autocomplete search"},
        {"name": "history",     "description": "Past interaction query log"},
        {"name": "ops",         "description": "Health check and operational endpoints"},
    ],
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ---------------------------------------------------------------------------
# Middleware — order matters: outermost first
# ---------------------------------------------------------------------------

# 1. Request ID (must be first so all subsequent middleware + logs get the ID)
app.add_middleware(RequestIDMiddleware)

# 2. CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

# 3. Rate limiting
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)
app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler,
)

# ---------------------------------------------------------------------------
# Global exception handler — always return JSON (never HTML)
# ---------------------------------------------------------------------------

@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    logger.error(
        "Unhandled exception",
        request_id=request_id,
        path=request.url.path,
        error=str(exc),
        exc_info=True,
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": "An unexpected error occurred. Please try again.",
            "request_id": request_id,
        },
    )

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

_PREFIX = f"/api/{settings.api_version}"

app.include_router(interaction.router, prefix=_PREFIX, tags=["interaction"])
app.include_router(drugs.router,       prefix=_PREFIX, tags=["drugs"])
app.include_router(history.router,     prefix=_PREFIX, tags=["history"])
app.include_router(health.router,      prefix=_PREFIX, tags=["ops"])
