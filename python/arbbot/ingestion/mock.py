"""Deterministic fixture-backed client for offline development/testing.

Mirrors the live client interface so the entire pipeline runs without network
access (ARBBOT_DATA_SOURCE=mock).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from dateutil import parser as dtparser

from arbbot.common.dedupe import market_dedupe_key
from arbbot.common.schemas import Exchange, Level, Market, OrderBook
from arbbot.ingestion.base import sort_asks, sort_bids

_FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures"


def _levels(arr: Any) -> list[Level]:
    return [Level(price=float(p), size=float(s)) for p, s in (arr or [])]


class MockClient:
    def __init__(self, exchange: Exchange, fixture_file: str) -> None:
        self.exchange_name = exchange.value
        self._exchange = exchange
        self._path = _FIXTURE_DIR / fixture_file

    async def aclose(self) -> None:  # noqa: D401 - interface parity
        return None

    async def fetch_markets(self, limit: int) -> list[tuple[Market, OrderBook]]:
        data = json.loads(self._path.read_text())
        seq = int(datetime.utcnow().timestamp() * 1000)
        out: list[tuple[Market, OrderBook]] = []
        for raw in data[:limit]:
            native_id = raw["native_id"]
            exp = dtparser.parse(raw["expiration"]) if raw.get("expiration") else None
            if self._exchange is Exchange.POLYMARKET:
                tom = {raw.get("yes_token", "yes"): "yes", raw.get("no_token", "no"): "no"}
            else:
                tom = {native_id: "yes"}
            payload = {"id": native_id, "yes": raw.get("yes_price"), "no": raw.get("no_price")}
            market = Market(
                exchange=self._exchange,
                native_id=native_id,
                dedupe_key=market_dedupe_key(self._exchange.value, native_id, payload),
                title=raw["title"],
                description=raw.get("description"),
                expiration=exp,
                outcome_type="binary",
                yes_price=raw.get("yes_price"),
                no_price=raw.get("no_price"),
                volume=raw.get("volume"),
                open_interest=raw.get("open_interest"),
                token_outcome_map=tom,
                raw=raw,
            )
            b = raw.get("book", {})
            book = OrderBook(
                exchange=self._exchange,
                native_id=native_id,
                book_sequence=seq,
                yes_bids=sort_bids(_levels(b.get("yes_bids"))),
                yes_asks=sort_asks(_levels(b.get("yes_asks"))),
                no_bids=sort_bids(_levels(b.get("no_bids"))),
                no_asks=sort_asks(_levels(b.get("no_asks"))),
                raw_book=b,
            )
            out.append((market, book))
        return out


def mock_clients() -> list[MockClient]:
    return [
        MockClient(Exchange.KALSHI, "kalshi_markets.json"),
        MockClient(Exchange.POLYMARKET, "polymarket_markets.json"),
    ]
