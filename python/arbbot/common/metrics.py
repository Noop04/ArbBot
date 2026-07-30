"""Prometheus metrics. Domain-specific signals, not just CPU/latency.

These cover the structured observability surface from the plan: scrape lag,
embedding latency, ANN query latency, validation reject reasons, opportunity
age, paper-fill latency, reconciliation delta, and PnL by strategy.
"""
from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

# --- Ingestion ---
MARKETS_INGESTED = Counter(
    "arbbot_markets_ingested_total", "Markets ingested", ["exchange"]
)
INGEST_ERRORS = Counter(
    "arbbot_ingest_errors_total", "Ingestion errors", ["exchange", "kind"]
)
SCRAPE_LAG = Histogram(
    "arbbot_scrape_lag_seconds",
    "Lag between upstream market timestamp and ingestion",
    ["exchange"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60),
)

# --- Embeddings / ANN ---
EMBED_LATENCY = Histogram(
    "arbbot_embed_latency_seconds",
    "Embedding compute latency per batch",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2),
)
ANN_QUERY_LATENCY = Histogram(
    "arbbot_ann_query_latency_seconds",
    "FAISS ANN query latency",
    buckets=(0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1),
)
FAISS_INDEX_SIZE = Gauge("arbbot_faiss_index_size", "Vectors in the FAISS index")

# --- Matching / validation ---
MATCHING_LATENCY = Histogram(
    "arbbot_matching_latency_seconds", "End-to-end matching latency per market"
)
CANDIDATES = Counter("arbbot_candidate_matches_total", "Candidate matches produced")
VALIDATION_REJECTS = Counter(
    "arbbot_validation_rejects_total", "Validation rejections", ["reason"]
)

# --- Detection ---
DETECTION_LATENCY = Histogram(
    "arbbot_detection_latency_seconds", "Arbitrage detection latency per candidate"
)
OPPORTUNITIES = Counter(
    "arbbot_opportunities_total", "Opportunities surfaced", ["direction"]
)
OPPORTUNITY_AGE = Histogram(
    "arbbot_opportunity_age_seconds",
    "Age from detection to execution consumption",
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30),
)

# --- Execution ---
PAPER_FILL_LATENCY = Histogram(
    "arbbot_paper_fill_latency_seconds", "Paper fill simulation latency"
)
RECONCILIATION_DELTA = Histogram(
    "arbbot_reconciliation_delta",
    "Expected vs simulated fill delta (absolute)",
    buckets=(0, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1, 5),
)
PNL_BY_STRATEGY = Gauge(
    "arbbot_pnl", "Realized + unrealized PnL", ["strategy", "kind"]
)
ERRORS = Counter("arbbot_errors_total", "Errors", ["component"])
