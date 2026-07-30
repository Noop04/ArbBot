"""Idempotent Postgres persistence helpers.

All writes are keyed on dedupe/version columns so replays, retries, and
websocket reconnects never create duplicate rows.
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

from arbbot.common.db import connection
from arbbot.common.schemas import CanonicalIdentity, Market, OrderBook


async def upsert_market(market: Market) -> tuple[int, int, bool]:
    """Insert or update a market. Bumps market_version only when content (the
    dedupe_key) actually changes. Returns (market_id, market_version, changed)."""
    sql = text(
        """
        INSERT INTO markets (exchange, native_id, market_version, dedupe_key, title,
            description, expiration, outcome_type, yes_price, no_price, volume,
            open_interest, raw)
        VALUES (:exchange, :native_id, 1, :dedupe_key, :title, :description,
            :expiration, :outcome_type, :yes_price, :no_price, :volume,
            :open_interest, CAST(:raw AS JSONB))
        ON CONFLICT (exchange, native_id) DO UPDATE SET
            market_version = CASE WHEN markets.dedupe_key <> EXCLUDED.dedupe_key
                THEN markets.market_version + 1 ELSE markets.market_version END,
            dedupe_key = EXCLUDED.dedupe_key,
            title = EXCLUDED.title,
            description = EXCLUDED.description,
            expiration = EXCLUDED.expiration,
            outcome_type = EXCLUDED.outcome_type,
            yes_price = EXCLUDED.yes_price,
            no_price = EXCLUDED.no_price,
            volume = EXCLUDED.volume,
            open_interest = EXCLUDED.open_interest,
            raw = EXCLUDED.raw,
            updated_at = now()
        RETURNING id, market_version,
            (markets.dedupe_key IS DISTINCT FROM EXCLUDED.dedupe_key) AS changed
        """
    )
    async with connection() as conn:
        row = (
            await conn.execute(
                sql,
                {
                    "exchange": market.exchange.value,
                    "native_id": market.native_id,
                    "dedupe_key": market.dedupe_key,
                    "title": market.title,
                    "description": market.description,
                    "expiration": market.expiration,
                    "outcome_type": market.outcome_type,
                    "yes_price": market.yes_price,
                    "no_price": market.no_price,
                    "volume": market.volume,
                    "open_interest": market.open_interest,
                    "raw": json.dumps(market.raw, default=str),
                },
            )
        ).one()
    # On a fresh insert, ON CONFLICT's "changed" expression sees the same row;
    # treat version==1 with no prior as changed.
    return int(row.id), int(row.market_version), bool(row.changed) or row.market_version == 1


async def upsert_canonical(market_id: int, version: int, ident: CanonicalIdentity) -> None:
    sql = text(
        """
        INSERT INTO canonical_markets (market_id, market_version, asset, event,
            threshold, threshold_op, event_date, venue, outcome_type, currency,
            token_outcome_map, template_text)
        VALUES (:market_id, :version, :asset, :event, :threshold, :threshold_op,
            :event_date, :venue, :outcome_type, :currency,
            CAST(:tom AS JSONB), :template_text)
        ON CONFLICT (market_id, market_version) DO UPDATE SET
            asset = EXCLUDED.asset, event = EXCLUDED.event,
            threshold = EXCLUDED.threshold, threshold_op = EXCLUDED.threshold_op,
            event_date = EXCLUDED.event_date, venue = EXCLUDED.venue,
            outcome_type = EXCLUDED.outcome_type, currency = EXCLUDED.currency,
            token_outcome_map = EXCLUDED.token_outcome_map,
            template_text = EXCLUDED.template_text
        """
    )
    async with connection() as conn:
        await conn.execute(
            sql,
            {
                "market_id": market_id,
                "version": version,
                "asset": ident.asset,
                "event": ident.event,
                "threshold": ident.threshold,
                "threshold_op": ident.threshold_op,
                "event_date": ident.event_date,
                "venue": ident.venue.value if ident.venue else None,
                "outcome_type": ident.outcome_type,
                "currency": ident.currency,
                "tom": json.dumps(ident.token_outcome_map, default=str),
                "template_text": ident.template_text,
            },
        )


async def upsert_orderbook(market_id: int, book: OrderBook) -> None:
    payload = {
        "raw": json.dumps(book.raw_book, default=str),
        "unified": json.dumps(
            {
                "yes_bids": [[l.price, l.size] for l in book.yes_bids],
                "yes_asks": [[l.price, l.size] for l in book.yes_asks],
                "no_bids": [[l.price, l.size] for l in book.no_bids],
                "no_asks": [[l.price, l.size] for l in book.no_asks],
            }
        ),
    }
    async with connection() as conn:
        await conn.execute(
            text(
                """
                INSERT INTO orderbooks (market_id, book_sequence, raw_book, unified_book, ts)
                VALUES (:mid, :seq, CAST(:raw AS JSONB), CAST(:unified AS JSONB), now())
                ON CONFLICT (market_id) DO UPDATE SET
                    book_sequence = EXCLUDED.book_sequence,
                    raw_book = EXCLUDED.raw_book,
                    unified_book = EXCLUDED.unified_book,
                    ts = now()
                WHERE EXCLUDED.book_sequence > orderbooks.book_sequence
                """
            ),
            {"mid": market_id, "seq": book.book_sequence, **payload},
        )
        # Append-only history (idempotent on (market_id, book_sequence)).
        await conn.execute(
            text(
                """
                INSERT INTO historical_book_snapshots
                    (market_id, book_sequence, raw_book, unified_book, ts)
                VALUES (:mid, :seq, CAST(:raw AS JSONB), CAST(:unified AS JSONB), now())
                ON CONFLICT (market_id, book_sequence) DO NOTHING
                """
            ),
            {"mid": market_id, "seq": book.book_sequence, **payload},
        )


async def fetch_unified_book(market_id: int) -> dict[str, Any] | None:
    async with connection() as conn:
        row = (
            await conn.execute(
                text("SELECT unified_book, book_sequence FROM orderbooks WHERE market_id = :m"),
                {"m": market_id},
            )
        ).first()
    if not row:
        return None
    book = row.unified_book if isinstance(row.unified_book, dict) else json.loads(row.unified_book)
    book["book_sequence"] = row.book_sequence
    return book
