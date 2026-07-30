# ArbBot — Cross-Exchange Prediction Market Arbitrage (Phased MVP)

A locally-runnable, polyglot (Python + Rust) platform that ingests live
Kalshi/Polymarket market data, semantically matches markets that represent the
same underlying event, validates structurally, detects fee/slippage-adjusted
arbitrage, **paper-executes** via a Rust engine, backtests, and exposes
Prometheus/Grafana observability.

> Execution is **paper-only**: fills are simulated against captured order books.
> No real funds, no live order placement.

## Pipeline

```
Kalshi / Polymarket
      -> Async ingestion (versioned, idempotent; raw + unified books)
      -> Canonical identity {asset, event, threshold, date, venue, outcome_type}
      -> Sentence-Transformer embedding
      -> FAISS HNSW ANN (top-k candidates, no O(n^2))
      -> Structured validation (dates / strikes / entities / currency)
      -> Arbitrage detection (arb_core: VWAP / slippage / edge)
      -> Redis live-opps stream
      -> Rust execution-engine (risk -> paper fills -> reconciliation)
      -> PostgreSQL  (+ historical book snapshots for backtests)
```

The Rust `arb_core` crate is the **single** implementation of VWAP / slippage /
arbitrage-edge math, linked by the execution engine and imported by Python
(detector + backtest), so backtest and live(-paper) can never disagree.

## Quick start (Docker)

```bash
cp .env.example .env          # defaults to ARBBOT_DATA_SOURCE=mock
docker compose up -d --build  # postgres, redis, prometheus, grafana + services
```

- API + metrics: http://localhost:8000 ( `/health`, `/opportunities`, `/positions`, `/matches`, `/metrics` )
- Execution engine: http://localhost:8081/health , `/metrics`
- Prometheus: http://localhost:9090
- Grafana: http://localhost:3000 (anonymous admin; "ArbBot Overview" dashboard)

Switch to live public data with `ARBBOT_DATA_SOURCE=live` in `.env`.

## Local dev (host)

```bash
make setup        # uv venv (py3.12) + deps + builds arb_core via maturin
make test         # python + rust tests
make build-exec   # build the execution-engine binary
```

Run stages individually:

```bash
uv run python -m arbbot.cli ingest      # ingestion loop
uv run python -m arbbot.cli pipeline    # embed -> match -> validate -> detect
uv run python -m arbbot.cli backtest    # replay engine + metrics
uv run python -m arbbot.cli kill on|off # toggle the kill switch
```

## Data model (PostgreSQL)

`markets`, `canonical_markets`, `orderbooks` (raw + unified),
`historical_book_snapshots`, `candidate_matches` (review/explainability queue),
`opportunities`, `executions`, `fill_reconciliations`, `positions`. See
[db/migrations/0001_init.sql](db/migrations/0001_init.sql).

## Observability

Domain metrics (not just CPU/latency): scrape lag, embedding latency, ANN query
latency, validation reject reasons, opportunity age, paper-fill latency,
reconciliation delta, and PnL by strategy. An OpenTelemetry tracing seam spans
ingestion -> identity -> match -> detect -> execute.

## What is intentionally a seam (not built in this MVP)

These are wired as clean extension points so they slot in without rework:

| Spec component | MVP choice | Seam |
| --- | --- | --- |
| Kafka queue | Redis Streams | `common/bus.py` `MessageBus` protocol; `ARBBOT_BUS_BACKEND=kafka` |
| AWS (EC2/RDS/S3/SQS/Secrets) | docker-compose + env | env-driven config in `common/config.py` / Rust `config.rs` |
| Live order placement | paper fills | execution-engine leg simulation; swap `execute_leg` for real API client |
| 99.9% HA / failover | single node | retry/backoff + idempotent consumers already in place |
| Rust ports of matching | Python matching + Rust math | `arb_core` already isolates the latency-critical math |

## Layout

- `python/arbbot/` — `common`, `ingestion`, `identity`, `embeddings`, `matching`, `validation`, `arbitrage`, `backtest`, `api`
- `rust/arb-core/` — PyO3 math library (shared by detector/backtest/execution)
- `rust/execution-engine/` — Rust paper execution service
- `db/migrations/` — SQL schema
- `ops/` — Prometheus + Grafana provisioning
