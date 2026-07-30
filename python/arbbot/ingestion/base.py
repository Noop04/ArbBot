"""Shared ingestion utilities: client protocol + price parsing."""
from __future__ import annotations

from typing import Protocol

from arbbot.common.schemas import Level, Market, OrderBook


class ExchangeClient(Protocol):
    exchange_name: str

    async def fetch_markets(self, limit: int) -> list[tuple[Market, OrderBook]]:
        """Return (market, orderbook) pairs."""
        ...

    async def aclose(self) -> None: ...


def to_float(value: object, default: float | None = None) -> float | None:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def sort_bids(levels: list[Level]) -> list[Level]:
    return sorted(levels, key=lambda l: l.price, reverse=True)


def sort_asks(levels: list[Level]) -> list[Level]:
    return sorted(levels, key=lambda l: l.price)
