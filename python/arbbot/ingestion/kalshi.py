"""Kalshi public market data client (no auth required for reads).

Endpoints (https://api.elections.kalshi.com/trade-api/v2):
  GET /markets?limit=&cursor=&status=open
  GET /markets/{ticker}/orderbook

Kalshi returns only *bids* for YES and NO; a YES bid at price x is equivalent to
a NO ask at 1-x (and vice versa), so we synthesize both ask ladders. Prices may
be fixed-point dollar strings (post-migration) or integer cents (legacy); both
are handled.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import httpx
from dateutil import parser as dtparser
from tenacity import retry, stop_after_attempt, wait_exponential_jitter

from arbbot.common.config import get_settings
from arbbot.common.dedupe import market_dedupe_key
from arbbot.common.rate_limit import RateLimiter
from arbbot.common.schemas import Exchange, Level, Market, OrderBook
from arbbot.ingestion.base import sort_asks, sort_bids, to_float


class KalshiClient:
    exchange_name = "kalshi"

    def __init__(self) -> None:
        s = get_settings()
        self._base = s.kalshi_base
        self._client = httpx.AsyncClient(timeout=15.0, base_url=self._base)
        self._rl = RateLimiter("kalshi", s.kalshi_rps)

    async def aclose(self) -> None:
        await self._client.aclose()

    @retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=0.5, max=8))
    async def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        await self._rl.acquire()
        resp = await self._client.get(path, params=params)
        resp.raise_for_status()
        return resp.json()

    async def fetch_markets(self, limit: int) -> list[tuple[Market, OrderBook]]:
        out: list[tuple[Market, OrderBook]] = []
        cursor: str | None = None
        fetched = 0
        while fetched < limit:
            page = await self._get(
                "/markets",
                {"limit": min(1000, limit - fetched), "status": "open", **({"cursor": cursor} if cursor else {})},
            )
            markets = page.get("markets", [])
            if not markets:
                break
            for raw in markets:
                market = self._to_market(raw)
                book = await self._fetch_book(market.native_id)
                out.append((market, book))
                fetched += 1
                if fetched >= limit:
                    break
            cursor = page.get("cursor")
            if not cursor:
                break
        return out

    def _to_market(self, raw: dict[str, Any]) -> Market:
        ticker = raw["ticker"]
        title = raw.get("title") or raw.get("subtitle") or ticker
        subtitle = raw.get("subtitle") or raw.get("yes_sub_title")
        desc = raw.get("rules_primary") or subtitle
        exp = None
        for key in ("expiration_time", "close_time", "latest_expiration_time"):
            if raw.get(key):
                try:
                    exp = dtparser.parse(raw[key])
                    break
                except (ValueError, TypeError):
                    pass
        yes_price = self._price(raw, "yes_ask", "yes_bid", "last_price")
        no_price = self._price(raw, "no_ask", "no_bid")
        payload = {
            "ticker": ticker,
            "yes_bid": raw.get("yes_bid"),
            "no_bid": raw.get("no_bid"),
            "last_price": raw.get("last_price"),
            "status": raw.get("status"),
        }
        return Market(
            exchange=Exchange.KALSHI,
            native_id=ticker,
            dedupe_key=market_dedupe_key("kalshi", ticker, payload),
            title=title,
            description=desc,
            expiration=exp,
            outcome_type="binary",
            yes_price=yes_price,
            no_price=no_price,
            volume=to_float(raw.get("volume")),
            open_interest=to_float(raw.get("open_interest")),
            token_outcome_map={ticker: "yes"},
            raw=raw,
        )

    @staticmethod
    def _price(raw: dict[str, Any], *keys: str) -> float | None:
        for k in keys:
            # Prefer fixed-point dollar fields when present.
            dk = f"{k}_dollars"
            if raw.get(dk) is not None:
                return to_float(raw[dk])
            if raw.get(k) is not None:
                v = to_float(raw[k])
                if v is not None:
                    return v / 100.0 if v > 1.0 else v
        return None

    async def _fetch_book(self, ticker: str) -> OrderBook:
        seq = int(datetime.utcnow().timestamp() * 1000)
        try:
            data = await self._get(f"/markets/{ticker}/orderbook", {"depth": 100})
        except Exception:
            return OrderBook(exchange=Exchange.KALSHI, native_id=ticker, book_sequence=seq, raw_book={})
        ob = data.get("orderbook") or data.get("orderbook_fp") or {}
        yes_levels = self._levels(ob.get("yes") or ob.get("yes_dollars"))
        no_levels = self._levels(ob.get("no") or ob.get("no_dollars"))

        # YES bids are the YES side; NO bids are the NO side.
        yes_bids = sort_bids(yes_levels)
        no_bids = sort_bids(no_levels)
        # Reciprocal asks: a NO bid at p == a YES ask at 1-p (and vice versa).
        yes_asks = sort_asks([Level(price=1.0 - l.price, size=l.size) for l in no_bids])
        no_asks = sort_asks([Level(price=1.0 - l.price, size=l.size) for l in yes_bids])
        return OrderBook(
            exchange=Exchange.KALSHI,
            native_id=ticker,
            book_sequence=seq,
            yes_bids=yes_bids,
            yes_asks=yes_asks,
            no_bids=no_bids,
            no_asks=no_asks,
            raw_book=data,
        )

    @staticmethod
    def _levels(arr: Any) -> list[Level]:
        levels: list[Level] = []
        if not arr:
            return levels
        for entry in arr:
            try:
                price = float(entry[0])
                size = float(entry[1])
            except (TypeError, ValueError, IndexError):
                continue
            # Legacy cents -> dollars.
            if price > 1.0:
                price = price / 100.0
            levels.append(Level(price=price, size=size))
        return levels


async def _selftest() -> None:  # pragma: no cover - manual smoke test
    client = KalshiClient()
    try:
        rows = await client.fetch_markets(3)
        for m, b in rows:
            print(m.native_id, m.title[:50], len(b.yes_asks), len(b.no_asks))
    finally:
        await client.aclose()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(_selftest())
