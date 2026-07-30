"""Shared async Redis client."""
from __future__ import annotations

import redis.asyncio as redis

from arbbot.common.config import get_settings

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _client
    if _client is None:
        settings = get_settings()
        _client = redis.from_url(settings.redis_url, decode_responses=True)
    return _client


async def kill_switch_active() -> bool:
    settings = get_settings()
    val = await get_redis().get(settings.kill_switch_key)
    return val in ("1", "true", "on")
