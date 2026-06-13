"""Request ID middleware.

For every incoming request:
1. Reads ``X-Request-ID`` from the request header (allows caller to supply their own).
2. Falls back to a freshly generated UUID4 if none is provided.
3. Binds the ID into structlog's async context so every log line emitted during
   that request automatically carries ``request_id``.
4. Injects ``X-Request-ID`` into the response headers for end-to-end tracing.
"""

from __future__ import annotations

import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = structlog.get_logger(__name__)


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())

        # Bind to structlog context for this coroutine / task tree
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            method=request.method,
            path=request.url.path,
        )

        # Make accessible to route handlers via request.state
        request.state.request_id = request_id

        response: Response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response
