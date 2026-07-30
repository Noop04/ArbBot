"""Polymarket public market data client (no auth required for reads).

  Gamma  (https://gamma-api.polymarket.com): GET /markets  -> discovery/metadata
  CLOB   (https://clob.polymarket.com):      POST /books   -> order books (<=500)

Each binary market has two CLOB tokens (YES / NO). We fetch both books so the
detector can buy either outcome; the token_id <-> outcome mapping is kept
explicit on the Market.
"""
from __future__ import annotations

import asyncio
import json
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


def _maybe_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


class PolymarketClient:
    exchange_name = "polymarket"

    def __init__(self) -> None:
        s = get_settings()
        self._gamma = httpx.AsyncClient(timeout=15.0, base_url=s.poly_gamma_base)
        self._clob = httpx.AsyncClient(timeout=15.0, base_url=s.poly_clob_base)
        self._rl = RateLimiter("polymarket", s.poly_rps)

    async def aclose(self) -> None:
        await self._gamma.aclose()
        await self._clob.aclose()

    @retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=0.5, max=8))
    async def _gamma_get(self, path: str, params: dict[str, Any]) -> Any:
        await self._rl.acquire()
        resp = await self._gamma.get(path, params=params)
        resp.raise_for_status()
        return resp.json()

    @retry(stop=stop_after_attempt(4), wait=wait_exponential_jitter(initial=0.5, max=8))
    async def _clob_books(self, token_ids: list[str]) -> list[dict[str, Any]]:
        await self._rl.acquire()
        resp = await self._clob.post("/books", json=[{"token_id": t} for t in token_ids])
        resp.raise_for_status()
        return resp.json()

    async def fetch_markets(self, limit: int) -> list[tuple[Market, OrderBook]]:
        out: list[tuple[Market, OrderBook]] = []
        offset = 0
        page_size = min(100, limit)
        while len(out) < limit:
            page = await self._gamma_get(
                "/markets",
                {"closed": "false", "limit": page_size, "offset": offset, "order": "volumeNum", "ascending": "false"},
            )
            if not page:
                break
            # Collect token ids to batch the book request.
            parsed: list[tuple[Market, str | None, str | None]] = []
            token_ids: list[str] = []
            for raw in page:
                market, yes_tok, no_tok = self._to_market(raw)
                if market is None:
                    continue
                parsed.append((market, yes_tok, no_tok))
                token_ids += [t for t in (yes_tok, no_tok) if t]
            books = {}
            if token_ids:
                try:
                    for b in await self._clob_books(token_ids):
                        books[b.get("asset_id")] = b
                except Exception:
                    books = {}
            for market, yes_tok, no_tok in parsed:
                ob = self._to_book(market.native_id, yes_tok, no_tok, books)
                out.append((market, ob))
                if len(out) >= limit:
                    break
            offset += page_size
        return out

    def _to_market(self, raw: dict[str, Any]) -> tuple[Market | None, str | None, str | None]:
        outcomes = _maybe_json(raw.get("outcomes")) or []
        token_ids = _maybe_json(raw.get("clobTokenIds")) or []
        prices = _maybe_json(raw.get("outcomePrices")) or []
        if not isinstance(token_ids, list) or len(token_ids) < 2:
            return None, None, None

        # Map YES/NO by outcome label where possible, else positional.
        yes_tok = no_tok = None
        yes_price = no_price = None
        for idx, label in enumerate(outcomes):
            lab = str(label).strip().lower()
            tok = token_ids[idx] if idx < len(token_ids) else None
            pr = to_float(prices[idx]) if idx < len(prices) else None
            if lab in ("yes", "y", "true"):
                yes_tok, yes_price = tok, pr
            elif lab in ("no", "n", "false"):
                no_tok, no_price = tok, pr
        if yes_tok is None and len(token_ids) >= 2:
            yes_tok, no_tok = token_ids[0], token_ids[1]
            if len(prices) >= 2:
                yes_price, no_price = to_float(prices[0]), to_float(prices[1])

        native_id = str(raw.get("conditionId") or raw.get("id") or raw.get("slug"))
        question = raw.get("question") or raw.get("title") or native_id
        exp = None
        if raw.get("endDate"):
            try:
                exp = dtparser.parse(raw["endDate"])
            except (ValueError, TypeError):
                pass
        payload = {
            "id": native_id,
            "yes_tok": yes_tok,
            "no_tok": no_tok,
            "outcomePrices": prices,
        }
        market = Market(
            exchange=Exchange.POLYMARKET,
            native_id=native_id,
            dedupe_key=market_dedupe_key("polymarket", native_id, payload),
            title=question,
            description=raw.get("description"),
            expiration=exp,
            outcome_type="binary",
            yes_price=yes_price,
            no_price=no_price,
            volume=to_float(raw.get("volumeNum") or raw.get("volume")),
            open_interest=to_float(raw.get("openInterest") or raw.get("liquidityNum")),
            token_outcome_map={**({yes_tok: "yes"} if yes_tok else {}), **({no_tok: "no"} if no_tok else {})},
            raw=raw,
        )
        return market, yes_tok, no_tok

    def _to_book(
        self,
        native_id: str,
        yes_tok: str | None,
        no_tok: str | None,
        books: dict[str, dict[str, Any]],
    ) -> OrderBook:
        seq = int(datetime.utcnow().timestamp() * 1000)
        yes_b = books.get(yes_tok or "", {})
        no_b = books.get(no_tok or "", {})
        return OrderBook(
            exchange=Exchange.POLYMARKET,
            native_id=native_id,
            book_sequence=seq,
            yes_bids=sort_bids(self._levels(yes_b.get("bids"))),
            yes_asks=sort_asks(self._levels(yes_b.get("asks"))),
            no_bids=sort_bids(self._levels(no_b.get("bids"))),
            no_asks=sort_asks(self._levels(no_b.get("asks"))),
            raw_book={"yes": yes_b, "no": no_b},
        )

    @staticmethod
    def _levels(arr: Any) -> list[Level]:
        levels: list[Level] = []
        if not arr:
            return levels
        for entry in arr:
            try:
                if isinstance(entry, dict):
                    price = float(entry["price"])
                    size = float(entry["size"])
                else:
                    price, size = float(entry[0]), float(entry[1])
            except (TypeError, ValueError, KeyError, IndexError):
                continue
            levels.append(Level(price=price, size=size))
        return levels


async def _selftest() -> None:  # pragma: no cover - manual smoke test
    client = PolymarketClient()
    try:
        rows = await client.fetch_markets(3)
        for m, b in rows:
            print(m.native_id, (m.title or "")[:50], len(b.yes_asks), len(b.no_asks))
    finally:
        await client.aclose()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(_selftest())
