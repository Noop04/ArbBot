//! Environment-driven config (mirrors the Python settings; AWS Secrets Manager
//! is the documented production seam).
use std::env;

#[derive(Clone, Debug)]
pub struct Config {
    pub database_url: String,
    pub redis_url: String,
    pub opp_stream: String,
    pub kill_switch_key: String,
    pub http_port: u16,
    pub poll_interval_ms: u64,
    pub max_retries: u32,
    pub max_position_size: f64,
    pub max_daily_loss: f64,
    pub max_market_exposure: f64,
    pub max_exchange_exposure: f64,
    pub strategy: String,
}

fn var(key: &str, default: &str) -> String {
    env::var(key).unwrap_or_else(|_| default.to_string())
}

fn varf(key: &str, default: f64) -> f64 {
    env::var(key).ok().and_then(|v| v.parse().ok()).unwrap_or(default)
}

impl Config {
    pub fn from_env() -> Self {
        Config {
            database_url: var("DATABASE_URL", "postgres://arbbot:arbbot@localhost:5432/arbbot"),
            redis_url: var("REDIS_URL", "redis://localhost:6379/0"),
            opp_stream: var("ARBBOT_BUS_OPP_STREAM", "arbbot.opportunities"),
            kill_switch_key: var("ARBBOT_KILL_SWITCH_KEY", "arbbot:kill_switch"),
            http_port: var("EXECUTION_HTTP_PORT", "8081").parse().unwrap_or(8081),
            poll_interval_ms: var("EXECUTION_POLL_INTERVAL_MS", "500").parse().unwrap_or(500),
            max_retries: var("EXECUTION_MAX_RETRIES", "3").parse().unwrap_or(3),
            max_position_size: varf("ARBBOT_MAX_POSITION_SIZE", 500.0),
            max_daily_loss: varf("ARBBOT_MAX_DAILY_LOSS", 250.0),
            max_market_exposure: varf("ARBBOT_MAX_MARKET_EXPOSURE", 1000.0),
            max_exchange_exposure: varf("ARBBOT_MAX_EXCHANGE_EXPOSURE", 5000.0),
            strategy: var("ARBBOT_STRATEGY", "cross_exchange_binary"),
        }
    }
}
