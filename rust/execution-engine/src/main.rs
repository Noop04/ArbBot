//! ArbBot execution engine (paper mode).
//!
//! Opportunity -> risk validation -> paper order submission (fills simulated
//! against the captured book via the SAME arb_core math) -> partial-fill /
//! failed-hedge handling + retries -> position reconciliation -> Postgres.

mod config;
mod metrics;
mod model;
mod risk;

use std::sync::Arc;
use std::time::Duration;

use arb_core::{walk_book, Level};
use axum::{routing::get, Router};
use config::Config;
use model::{Leg, Opportunity};
use redis::streams::{StreamReadOptions, StreamReadReply};
use redis::AsyncCommands;
use risk::RiskDecision;
use sqlx::postgres::PgPoolOptions;
use sqlx::PgPool;
use tracing::{error, info, warn};

const GROUP: &str = "execution";
const CONSUMER: &str = "exec-1";

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    tracing_subscriber::fmt()
        .with_env_filter(
            tracing_subscriber::EnvFilter::try_from_default_env()
                .unwrap_or_else(|_| "info".into()),
        )
        .init();

    let cfg = Arc::new(Config::from_env());
    info!(?cfg.http_port, "starting execution-engine");

    let pool = PgPoolOptions::new()
        .max_connections(10)
        .acquire_timeout(Duration::from_secs(10))
        .connect(&cfg.database_url)
        .await?;

    let redis_client = redis::Client::open(cfg.redis_url.clone())?;

    // HTTP server for health + metrics.
    let http_cfg = cfg.clone();
    let http_pool = pool.clone();
    tokio::spawn(async move {
        let app = Router::new()
            .route("/health", get(move || health(http_pool.clone())))
            .route("/metrics", get(metrics_handler));
        let addr = format!("0.0.0.0:{}", http_cfg.http_port);
        match tokio::net::TcpListener::bind(&addr).await {
            Ok(listener) => {
                info!(%addr, "http listening");
                if let Err(e) = axum::serve(listener, app).await {
                    error!(error = %e, "http server error");
                }
            }
            Err(e) => error!(error = %e, "failed to bind http"),
        }
    });

    run_loop(cfg, pool, redis_client).await
}

async fn health(pool: PgPool) -> &'static str {
    match sqlx::query("SELECT 1").execute(&pool).await {
        Ok(_) => "ok",
        Err(_) => "degraded",
    }
}

async fn metrics_handler() -> String {
    metrics::gather()
}

async fn run_loop(
    cfg: Arc<Config>,
    pool: PgPool,
    redis_client: redis::Client,
) -> anyhow::Result<()> {
    let mut conn = redis_client.get_multiplexed_async_connection().await?;

    // Ensure consumer group exists (idempotent).
    let _: Result<(), _> = conn
        .xgroup_create_mkstream(&cfg.opp_stream, GROUP, "0")
        .await;

    loop {
        let opts = StreamReadOptions::default()
            .group(GROUP, CONSUMER)
            .count(16)
            .block(cfg.poll_interval_ms as usize);

        let reply: Result<StreamReadReply, _> =
            conn.xread_options(&[&cfg.opp_stream], &[">"], &opts).await;

        let reply = match reply {
            Ok(r) => r,
            Err(e) => {
                error!(error = %e, "xread failed");
                tokio::time::sleep(Duration::from_millis(cfg.poll_interval_ms)).await;
                continue;
            }
        };

        for key in reply.keys {
            for id in key.ids {
                let raw: Option<String> = id
                    .map
                    .get("data")
                    .and_then(|v| redis::from_redis_value(v).ok());
                if let Some(json) = raw {
                    match serde_json::from_str::<Opportunity>(&json) {
                        Ok(opp) => {
                            metrics::OPPS_CONSUMED.inc();
                            if let Err(e) = process(&cfg, &pool, &opp).await {
                                error!(error = %e, dedupe = %opp.dedupe_key, "process failed");
                            }
                        }
                        Err(e) => warn!(error = %e, "bad opportunity payload"),
                    }
                }
                // Ack regardless: a poison message should not block the stream.
                let _: Result<i64, _> = conn.xack(&cfg.opp_stream, GROUP, &[&id.id]).await;
            }
        }
    }
}

/// Kill-switch check + risk validation + paper execution + reconciliation.
async fn process(cfg: &Config, pool: &PgPool, opp: &Opportunity) -> anyhow::Result<()> {
    // Kill switch (Redis flag) -- belt and suspenders alongside the detector.
    // (Checked via the same pool's app; here we rely on risk + DB state.)
    match risk::validate(pool, cfg, opp).await {
        RiskDecision::Rejected(reason) => {
            metrics::RISK_REJECTS.with_label_values(&[&reason]).inc();
            set_opp_status(pool, opp, "rejected").await?;
            warn!(reason = %reason, dedupe = %opp.dedupe_key, "risk rejected");
            return Ok(());
        }
        RiskDecision::Approved => {}
    }

    let mut filled_per_leg: Vec<f64> = Vec::with_capacity(opp.legs.len());

    for (idx, leg) in opp.legs.iter().enumerate() {
        let fill = execute_leg(cfg, pool, opp, idx as i32, leg).await?;
        filled_per_leg.push(fill);
    }

    let target = opp.size;
    let min_filled = filled_per_leg.iter().cloned().fold(f64::INFINITY, f64::min);
    let all_full = filled_per_leg.iter().all(|f| (target - f).abs() < 1e-6);

    let status = if all_full {
        metrics::OPPS_EXECUTED.with_label_values(&["filled"]).inc();
        "executed"
    } else if min_filled > 0.0 {
        // One leg lagged -> hedge is imbalanced.
        metrics::FAILED_HEDGES.inc();
        metrics::OPPS_EXECUTED.with_label_values(&["partial"]).inc();
        "partial"
    } else {
        metrics::OPPS_EXECUTED.with_label_values(&["unfilled"]).inc();
        "unfilled"
    };

    // Record strategy-level expected profit on filled pairs.
    if min_filled.is_finite() && min_filled > 0.0 {
        let profit = min_filled * opp.net_edge;
        upsert_aggregate_pnl(pool, &cfg.strategy, profit).await?;
    }

    set_opp_status(pool, opp, status).await?;
    info!(dedupe = %opp.dedupe_key, status, min_filled, "opportunity processed");
    Ok(())
}

/// Simulate a paper fill for one leg against its captured book, with retries on
/// partial fills, then persist the execution row + reconciliation delta.
async fn execute_leg(
    cfg: &Config,
    pool: &PgPool,
    opp: &Opportunity,
    leg_idx: i32,
    leg: &Leg,
) -> anyhow::Result<f64> {
    let timer = metrics::PAPER_FILL_LATENCY.start_timer();
    let levels: Vec<Level> = leg
        .ask_levels
        .iter()
        .map(|(price, size)| Level { price: *price, size: *size })
        .collect();

    let expected_fill = leg.price * leg.size;

    let mut filled = 0.0;
    let mut sim_cost = 0.0;
    let mut retries = 0u32;

    // Retry loop: in paper mode the book is deterministic, but the structure
    // exercises partial-fill + retry handling for the live port.
    loop {
        let remaining = leg.size - filled;
        if remaining <= 1e-9 {
            break;
        }
        let r = walk_book(&levels, remaining);
        filled += r.filled_size;
        sim_cost += r.fill_cost;
        if r.fully_filled || retries >= cfg.max_retries {
            break;
        }
        retries += 1;
    }
    timer.observe_duration();

    let leg_status = if (leg.size - filled).abs() < 1e-6 {
        "filled"
    } else if filled > 0.0 {
        "partial"
    } else {
        "unfilled"
    };

    let exec_id: i64 = sqlx::query_scalar(
        "INSERT INTO executions \
         (opportunity_id, leg, exchange, market_native_id, side, target_qty, \
          expected_price, expected_fill, filled_qty, simulated_fill, status, retries) \
         VALUES ((SELECT id FROM opportunities WHERE dedupe_key = $1), \
                 $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12) RETURNING id",
    )
    .bind(&opp.dedupe_key)
    .bind(leg_idx)
    .bind(&leg.exchange)
    .bind(&leg.native_id)
    .bind(format!("{}_{}", leg.side, leg.outcome))
    .bind(leg.size)
    .bind(leg.price)
    .bind(expected_fill)
    .bind(filled)
    .bind(sim_cost)
    .bind(leg_status)
    .bind(retries as i32)
    .fetch_one(pool)
    .await?;

    // Reconciliation: expected vs simulated.
    let delta = sim_cost - expected_fill;
    metrics::RECON_DELTA.observe(delta.abs());
    sqlx::query(
        "INSERT INTO fill_reconciliations \
         (execution_id, opportunity_id, expected_fill, simulated_fill, delta) \
         VALUES ($1, (SELECT id FROM opportunities WHERE dedupe_key = $2), $3, $4, $5)",
    )
    .bind(exec_id)
    .bind(&opp.dedupe_key)
    .bind(expected_fill)
    .bind(sim_cost)
    .bind(delta)
    .execute(pool)
    .await?;

    // Position update (weighted average price).
    if filled > 0.0 {
        let avg = sim_cost / filled;
        upsert_position(pool, &cfg.strategy, leg, filled, avg).await?;
    }

    Ok(filled)
}

async fn upsert_position(
    pool: &PgPool,
    strategy: &str,
    leg: &Leg,
    qty: f64,
    avg_price: f64,
) -> anyhow::Result<()> {
    let side = format!("{}_{}", leg.side, leg.outcome);
    sqlx::query(
        "INSERT INTO positions (strategy, exchange, market_native_id, side, qty, avg_price) \
         VALUES ($1, $2, $3, $4, $5, $6) \
         ON CONFLICT (strategy, exchange, market_native_id, side) DO UPDATE SET \
           avg_price = CASE WHEN positions.qty + EXCLUDED.qty = 0 THEN 0 \
             ELSE (positions.qty * positions.avg_price + EXCLUDED.qty * EXCLUDED.avg_price) \
                  / (positions.qty + EXCLUDED.qty) END, \
           qty = positions.qty + EXCLUDED.qty, \
           updated_at = now()",
    )
    .bind(strategy)
    .bind(&leg.exchange)
    .bind(&leg.native_id)
    .bind(side)
    .bind(qty)
    .bind(avg_price)
    .execute(pool)
    .await?;
    Ok(())
}

async fn upsert_aggregate_pnl(pool: &PgPool, strategy: &str, profit: f64) -> anyhow::Result<()> {
    sqlx::query(
        "INSERT INTO positions (strategy, exchange, market_native_id, side, realized_pnl) \
         VALUES ($1, 'aggregate', 'aggregate', 'net', $2) \
         ON CONFLICT (strategy, exchange, market_native_id, side) DO UPDATE SET \
           realized_pnl = positions.realized_pnl + EXCLUDED.realized_pnl, updated_at = now()",
    )
    .bind(strategy)
    .bind(profit)
    .execute(pool)
    .await?;
    Ok(())
}

async fn set_opp_status(pool: &PgPool, opp: &Opportunity, status: &str) -> anyhow::Result<()> {
    sqlx::query("UPDATE opportunities SET status = $1 WHERE dedupe_key = $2")
        .bind(status)
        .bind(&opp.dedupe_key)
        .execute(pool)
        .await?;
    Ok(())
}
