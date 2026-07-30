"""Distributed token-bucket rate limiter backed by Redis.

Used to respect Kalshi / Polymarket API limits across all ingestion workers.
"""
from __future__ import annotations

import asyncio
import time

from arbbot.common.redis_client import get_redis

# Atomic token-bucket refill+consume in Lua (avoids races across workers).
_LUA = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local requested = tonumber(ARGV[4])

local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
if tokens == nil then
  tokens = capacity
  ts = now
end
local delta = math.max(0, now - ts)
tokens = math.min(capacity, tokens + delta * rate)
local allowed = 0
if tokens >= requested then
  tokens = tokens - requested
  allowed = 1
end
redis.call('HMSET', key, 'tokens', tokens, 'ts', now)
redis.call('PEXPIRE', key, 60000)
return allowed
"""


class RateLimiter:
    def __init__(self, name: str, rate_per_sec: float, capacity: float | None = None) -> None:
        self.key = f"arbbot:ratelimit:{name}"
        self.rate = rate_per_sec
        self.capacity = capacity if capacity is not None else max(1.0, rate_per_sec)
        self._r = get_redis()

    async def acquire(self, tokens: float = 1.0) -> None:
        while True:
            allowed = await self._r.eval(
                _LUA, 1, self.key, self.rate, self.capacity, time.time(), tokens
            )
            if int(allowed) == 1:
                return
            await asyncio.sleep(1.0 / max(self.rate, 1.0))
