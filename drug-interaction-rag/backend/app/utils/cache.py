"""Redis caching decorator."""

import functools
import hashlib
import json
from typing import Any, Callable

import redis.asyncio as aioredis

from app.config import settings
from app.utils.logger import get_logger

logger = get_logger(__name__)

_redis: aioredis.Redis | None = None


async def get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(settings.redis_url, decode_responses=True)
    return _redis


def cache_response(ttl: int | None = None):
    """Async cache decorator — caches the return value in Redis as JSON."""

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs) -> Any:
            key_data = json.dumps({"args": str(args), "kwargs": kwargs}, sort_keys=True)
            cache_key = f"rag:{func.__name__}:{hashlib.md5(key_data.encode()).hexdigest()}"
            try:
                redis = await get_redis()
                cached = await redis.get(cache_key)
                if cached:
                    logger.debug("Cache hit: %s", cache_key)
                    return json.loads(cached)
                result = await func(*args, **kwargs)
                await redis.setex(cache_key, ttl or settings.cache_ttl_seconds, json.dumps(result))
                return result
            except Exception as exc:
                logger.warning("Cache error (%s), falling through: %s", cache_key, exc)
                return await func(*args, **kwargs)

        return wrapper

    return decorator
