-- ArbBot initial schema. Idempotent: safe to re-run.
-- Versioning + dedupe keys are first-class so replays / retries / WS reconnects
-- never create duplicate matches or opportunities.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------------------
-- markets: one row per (exchange, native_id). market_version bumps on content
-- change; dedupe_key is the content hash used for idempotent upserts.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS markets (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    exchange        TEXT        NOT NULL,
    native_id       TEXT        NOT NULL,
    market_version  INTEGER     NOT NULL DEFAULT 1,
    dedupe_key      TEXT        NOT NULL,
    title           TEXT        NOT NULL,
    description     TEXT,
    expiration      TIMESTAMPTZ,
    outcome_type    TEXT        NOT NULL DEFAULT 'binary',
    yes_price       NUMERIC,
    no_price        NUMERIC,
    volume          NUMERIC,
    open_interest   NUMERIC,
    raw             JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (exchange, native_id)
);
CREATE INDEX IF NOT EXISTS idx_markets_dedupe ON markets (dedupe_key);
CREATE INDEX IF NOT EXISTS idx_markets_exchange ON markets (exchange);

-- ---------------------------------------------------------------------------
-- canonical_markets: structured identity per (market_id, market_version).
-- token_outcome_map keeps Polymarket token_id <-> outcome explicit.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS canonical_markets (
    id                BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market_id         BIGINT      NOT NULL REFERENCES markets (id) ON DELETE CASCADE,
    market_version    INTEGER     NOT NULL,
    asset             TEXT,
    event             TEXT,
    threshold         NUMERIC,
    threshold_op      TEXT,
    event_date        TIMESTAMPTZ,
    venue             TEXT,
    outcome_type      TEXT,
    currency          TEXT,
    token_outcome_map JSONB       NOT NULL DEFAULT '{}'::jsonb,
    template_text     TEXT        NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (market_id, market_version)
);

-- ---------------------------------------------------------------------------
-- orderbooks: latest book per market. Stores BOTH the raw book exactly as
-- returned AND the normalized unified two-sided book.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS orderbooks (
    market_id     BIGINT      NOT NULL REFERENCES markets (id) ON DELETE CASCADE,
    book_sequence BIGINT      NOT NULL,
    raw_book      JSONB       NOT NULL,
    unified_book  JSONB       NOT NULL,
    ts            TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (market_id)
);

-- ---------------------------------------------------------------------------
-- historical_book_snapshots: append-only. Powers backtests, slippage checks,
-- and "why was this tradable?" debugging.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS historical_book_snapshots (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market_id     BIGINT      NOT NULL REFERENCES markets (id) ON DELETE CASCADE,
    book_sequence BIGINT      NOT NULL,
    raw_book      JSONB       NOT NULL,
    unified_book  JSONB       NOT NULL,
    ts            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (market_id, book_sequence)
);
CREATE INDEX IF NOT EXISTS idx_hist_book_market_ts ON historical_book_snapshots (market_id, ts);

-- ---------------------------------------------------------------------------
-- candidate_matches: EVERY candidate pair (the review / explainability queue).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS candidate_matches (
    id                  BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kalshi_market_id    BIGINT      NOT NULL REFERENCES markets (id) ON DELETE CASCADE,
    poly_market_id      BIGINT      NOT NULL REFERENCES markets (id) ON DELETE CASCADE,
    dedupe_key          TEXT        NOT NULL,
    similarity          NUMERIC     NOT NULL,
    date_match          BOOLEAN     NOT NULL DEFAULT false,
    strike_match        BOOLEAN     NOT NULL DEFAULT false,
    entity_match        BOOLEAN     NOT NULL DEFAULT false,
    confidence          NUMERIC     NOT NULL,
    reject_reason       TEXT,
    accepted            BOOLEAN     NOT NULL DEFAULT false,
    kalshi_version      INTEGER     NOT NULL,
    poly_version        INTEGER     NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_candidate_accepted ON candidate_matches (accepted, confidence);

-- ---------------------------------------------------------------------------
-- opportunities: surviving fee/slippage-adjusted arbs.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS opportunities (
    id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    candidate_match_id   BIGINT      REFERENCES candidate_matches (id) ON DELETE SET NULL,
    dedupe_key           TEXT        NOT NULL,
    strategy             TEXT        NOT NULL DEFAULT 'cross_exchange_binary',
    direction            TEXT        NOT NULL,
    gross_edge           NUMERIC     NOT NULL,
    fee_adj_edge         NUMERIC     NOT NULL,
    slippage_adj_edge    NUMERIC     NOT NULL,
    net_edge             NUMERIC     NOT NULL,
    size                 NUMERIC     NOT NULL,
    legs                 JSONB       NOT NULL,
    source_book_sequences JSONB      NOT NULL DEFAULT '{}'::jsonb,
    status               TEXT        NOT NULL DEFAULT 'detected',
    detected_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_opportunities_status ON opportunities (status);

-- ---------------------------------------------------------------------------
-- executions: per-leg paper orders, with expected vs simulated fills.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS executions (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    opportunity_id  BIGINT      NOT NULL REFERENCES opportunities (id) ON DELETE CASCADE,
    leg             INTEGER     NOT NULL,
    exchange        TEXT        NOT NULL,
    market_native_id TEXT       NOT NULL,
    side            TEXT        NOT NULL,
    target_qty      NUMERIC     NOT NULL,
    expected_price  NUMERIC     NOT NULL,
    expected_fill   NUMERIC     NOT NULL,
    filled_qty      NUMERIC     NOT NULL DEFAULT 0,
    simulated_fill  NUMERIC     NOT NULL DEFAULT 0,
    status          TEXT        NOT NULL DEFAULT 'pending',
    retries         INTEGER     NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_executions_opp ON executions (opportunity_id);

-- ---------------------------------------------------------------------------
-- fill_reconciliations: expected vs simulated fill delta (paper mode).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS fill_reconciliations (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    execution_id   BIGINT      NOT NULL REFERENCES executions (id) ON DELETE CASCADE,
    opportunity_id BIGINT      NOT NULL REFERENCES opportunities (id) ON DELETE CASCADE,
    expected_fill  NUMERIC     NOT NULL,
    simulated_fill NUMERIC     NOT NULL,
    delta          NUMERIC     NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------------------
-- positions: exposure + PnL, tagged by strategy.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS positions (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    strategy        TEXT        NOT NULL DEFAULT 'cross_exchange_binary',
    exchange        TEXT        NOT NULL,
    market_native_id TEXT       NOT NULL,
    side            TEXT        NOT NULL,
    qty             NUMERIC     NOT NULL DEFAULT 0,
    avg_price       NUMERIC     NOT NULL DEFAULT 0,
    realized_pnl    NUMERIC     NOT NULL DEFAULT 0,
    unrealized_pnl  NUMERIC     NOT NULL DEFAULT 0,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (strategy, exchange, market_native_id, side)
);
