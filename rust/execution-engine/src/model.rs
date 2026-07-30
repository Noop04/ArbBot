//! Wire model for opportunities consumed off the bus.
use serde::Deserialize;

#[derive(Debug, Clone, Deserialize)]
pub struct Leg {
    pub exchange: String,
    pub native_id: String,
    pub outcome: String,
    pub side: String,
    pub price: f64,
    pub size: f64,
    /// Snapshot of ask levels used at detection time so paper fills replay the
    /// exact book state the detector saw.
    #[serde(default)]
    pub ask_levels: Vec<(f64, f64)>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Opportunity {
    pub dedupe_key: String,
    #[serde(default)]
    pub opportunity_id: Option<i64>,
    #[serde(default = "default_strategy")]
    pub strategy: String,
    pub direction: String,
    pub size: f64,
    pub net_edge: f64,
    pub legs: Vec<Leg>,
}

fn default_strategy() -> String {
    "cross_exchange_binary".to_string()
}
