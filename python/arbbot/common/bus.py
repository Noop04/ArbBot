"""Message-bus abstraction.

Default backend is Redis Streams. The `MessageBus` protocol is the seam where a
KafkaBus (Redpanda/MSK) drops in later without touching producers/consumers --
this is the documented path to the spec's Kafka queue.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any, Protocol

from arbbot.common.config import get_settings
from arbbot.common.redis_client import get_redis


class MessageBus(Protocol):
    async def publish(self, stream: str, payload: dict[str, Any]) -> str: ...

    def consume(
        self, stream: str, group: str, consumer: str
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]: ...

    async def ack(self, stream: str, group: str, msg_id: str) -> None: ...


class RedisStreamBus:
    """Redis Streams implementation with consumer groups (idempotent + replayable)."""

    def __init__(self) -> None:
        self._r = get_redis()

    async def publish(self, stream: str, payload: dict[str, Any]) -> str:
        return await self._r.xadd(stream, {"data": json.dumps(payload, default=str)})

    async def ensure_group(self, stream: str, group: str) -> None:
        try:
            await self._r.xgroup_create(stream, group, id="0", mkstream=True)
        except Exception as exc:  # group already exists
            if "BUSYGROUP" not in str(exc):
                raise

    async def consume(
        self, stream: str, group: str, consumer: str, block_ms: int = 5000, count: int = 64
    ) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        await self.ensure_group(stream, group)
        while True:
            resp = await self._r.xreadgroup(
                group, consumer, {stream: ">"}, count=count, block=block_ms
            )
            if not resp:
                continue
            for _stream, messages in resp:
                for msg_id, fields in messages:
                    payload = json.loads(fields["data"])
                    yield msg_id, payload

    async def ack(self, stream: str, group: str, msg_id: str) -> None:
        await self._r.xack(stream, group, msg_id)


def get_bus() -> RedisStreamBus:
    settings = get_settings()
    if settings.bus_backend == "kafka":
        raise NotImplementedError(
            "Kafka backend is a documented seam; set ARBBOT_BUS_BACKEND=redis for the MVP."
        )
    return RedisStreamBus()
