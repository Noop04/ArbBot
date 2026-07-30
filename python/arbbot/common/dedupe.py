"""Dedupe-key and content-version helpers for idempotency."""
from __future__ import annotations

import hashlib
import json
from typing import Any


def content_hash(payload: Any) -> str:
    """Stable hash of a JSON-serializable payload."""
    blob = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def market_dedupe_key(exchange: str, native_id: str, payload: Any) -> str:
    """Identifies a specific *version* of a market by its content."""
    return f"{exchange}:{native_id}:{content_hash(payload)[:16]}"


def match_dedupe_key(
    kalshi_native: str, poly_native: str, kalshi_version: int, poly_version: int
) -> str:
    """Stable across re-evaluations of the same market versions."""
    a, b = sorted([f"{kalshi_native}@{kalshi_version}", f"{poly_native}@{poly_version}"])
    return f"match:{a}:{b}"


def opportunity_dedupe_key(
    match_dedupe: str, direction: str, k_book_seq: int, p_book_seq: int
) -> str:
    """Unique per (match version, direction, book sequences) so the same book
    state never yields duplicate opportunities."""
    return f"opp:{match_dedupe}:{direction}:{k_book_seq}:{p_book_seq}"
