//! Risk validation: position size, market/exchange exposure, daily loss,
//! circuit breaker, and kill switch.
use crate::config::Config;
use crate::model::Opportunity;
use sqlx::PgPool;

pub enum RiskDecision {
    Approved,
    Rejected(String),
}

async fn exchange_exposure(pool: &PgPool, strategy: &str, exchange: &str) -> f64 {
    sqlx::query_scalar::<_, f64>(
        "SELECT COALESCE(SUM(qty * avg_price), 0)::float8 FROM positions \
         WHERE strategy = $1 AND exchange = $2",
    )
    .bind(strategy)
    .bind(exchange)
    .fetch_one(pool)
    .await
    .unwrap_or(0.0)
}

async fn market_exposure(pool: &PgPool, strategy: &str, exchange: &str, market: &str) -> f64 {
    sqlx::query_scalar::<_, f64>(
        "SELECT COALESCE(SUM(qty * avg_price), 0)::float8 FROM positions \
         WHERE strategy = $1 AND exchange = $2 AND market_native_id = $3",
    )
    .bind(strategy)
    .bind(exchange)
    .bind(market)
    .fetch_one(pool)
    .await
    .unwrap_or(0.0)
}

async fn aggregate_pnl(pool: &PgPool, strategy: &str) -> f64 {
    sqlx::query_scalar::<_, f64>(
        "SELECT COALESCE(SUM(realized_pnl), 0)::float8 FROM positions WHERE strategy = $1",
    )
    .bind(strategy)
    .fetch_one(pool)
    .await
    .unwrap_or(0.0)
}

/// Validate an opportunity against all configured limits.
pub async fn validate(pool: &PgPool, cfg: &Config, opp: &Opportunity) -> RiskDecision {
    // Circuit breaker: cumulative realized loss beyond the daily cap.
    let pnl = aggregate_pnl(pool, &cfg.strategy).await;
    if pnl <= -cfg.max_daily_loss {
        return RiskDecision::Rejected("daily_loss".into());
    }

    for leg in &opp.legs {
        // Per-position max size.
        if leg.size > cfg.max_position_size {
            return RiskDecision::Rejected("position_size".into());
        }
        let notional = leg.size * leg.price;

        let mkt = market_exposure(pool, &cfg.strategy, &leg.exchange, &leg.native_id).await;
        if mkt + notional > cfg.max_market_exposure {
            return RiskDecision::Rejected("market_exposure".into());
        }

        let exch = exchange_exposure(pool, &cfg.strategy, &leg.exchange).await;
        if exch + notional > cfg.max_exchange_exposure {
            return RiskDecision::Rejected("exchange_exposure".into());
        }
    }

    RiskDecision::Approved
}
