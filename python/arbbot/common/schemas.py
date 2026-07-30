"""Canonical pydantic schemas shared across the pipeline.

Versioning (`market_version`, `book_sequence`) and `dedupe_key` are first-class
so replays / retries / WS reconnects are idempotent end-to-end.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Exchange(str, Enum):
    KALSHI = "kalshi"
    POLYMARKET = "polymarket"


class Outcome(str, Enum):
    YES = "yes"
    NO = "no"


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


class Level(BaseModel):
    """A single order book price level."""

    price: float
    size: float


class OrderBook(BaseModel):
    """Unified book carrying the ladders we can BUY for each outcome, plus the
    raw payload it was derived from.

    Both outcomes are buyable on both venues, so we keep both ask ladders:
      - `yes_asks`: ladder to buy YES (best/lowest price first)
      - `no_asks`:  ladder to buy NO  (best/lowest price first)
    For Kalshi these are synthesized from the reciprocal bids (a YES bid at x ==
    a NO ask at 1-x, and vice versa). `raw_book` always retains the exact
    upstream payload so normalization can never silently hide an edge-case bug.
    """

    exchange: Exchange
    native_id: str
    book_sequence: int
    yes_bids: list[Level] = Field(default_factory=list)  # best/highest first
    yes_asks: list[Level] = Field(default_factory=list)  # best/lowest first
    no_bids: list[Level] = Field(default_factory=list)
    no_asks: list[Level] = Field(default_factory=list)
    raw_book: dict[str, Any] = Field(default_factory=dict)
    ts: datetime = Field(default_factory=datetime.utcnow)


class Market(BaseModel):
    exchange: Exchange
    native_id: str
    market_version: int = 1
    dedupe_key: str = ""
    title: str
    description: str | None = None
    expiration: datetime | None = None
    outcome_type: str = "binary"
    yes_price: float | None = None
    no_price: float | None = None
    volume: float | None = None
    open_interest: float | None = None
    # token_id <-> outcome (Polymarket) / ticker <-> outcome (Kalshi)
    token_outcome_map: dict[str, str] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)


class CanonicalIdentity(BaseModel):
    """Structured identity parsed from a Market BEFORE embedding/matching.

    Validation operates on these fields rather than free text, which sharply
    reduces false positives (e.g. BTC>150k must not match BTC>160k).
    """

    asset: str | None = None
    event: str | None = None
    threshold: float | None = None
    threshold_op: str | None = None  # ">", ">=", "<", "<=", "=="
    event_date: datetime | None = None
    venue: Exchange | None = None
    outcome_type: str = "binary"
    currency: str | None = None
    token_outcome_map: dict[str, str] = Field(default_factory=dict)
    template_text: str = ""


class MatchResult(BaseModel):
    similarity: float
    date_match: bool = False
    strike_match: bool = False
    entity_match: bool = False
    confidence: float = 0.0
    reject_reason: str | None = None

    @property
    def accepted(self) -> bool:
        return self.reject_reason is None


class OpportunityLeg(BaseModel):
    exchange: Exchange
    native_id: str
    outcome: Outcome
    side: Side
    price: float  # VWAP estimated fill price
    size: float


class Direction(str, Enum):
    YESA_NOB = "yes_a_no_b"
    NOA_YESB = "no_a_yes_b"


class Opportunity(BaseModel):
    dedupe_key: str
    strategy: str = "cross_exchange_binary"
    direction: Direction
    gross_edge: float
    fee_adj_edge: float
    slippage_adj_edge: float
    net_edge: float
    size: float
    legs: list[OpportunityLeg]
    source_book_sequences: dict[str, int] = Field(default_factory=dict)
    candidate_match_id: int | None = None
