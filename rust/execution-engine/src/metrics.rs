//! Prometheus metrics for the execution engine.
use once_cell::sync::Lazy;
use prometheus::{Histogram, HistogramOpts, IntCounter, IntCounterVec, Opts, Registry};

pub static REGISTRY: Lazy<Registry> = Lazy::new(Registry::new);

pub static OPPS_CONSUMED: Lazy<IntCounter> = Lazy::new(|| {
    let c = IntCounter::new("arbbot_exec_opps_consumed_total", "Opportunities consumed").unwrap();
    REGISTRY.register(Box::new(c.clone())).ok();
    c
});

pub static OPPS_EXECUTED: Lazy<IntCounterVec> = Lazy::new(|| {
    let c = IntCounterVec::new(
        Opts::new("arbbot_exec_opps_executed_total", "Opportunities by outcome"),
        &["result"],
    )
    .unwrap();
    REGISTRY.register(Box::new(c.clone())).ok();
    c
});

pub static RISK_REJECTS: Lazy<IntCounterVec> = Lazy::new(|| {
    let c = IntCounterVec::new(
        Opts::new("arbbot_exec_risk_rejects_total", "Risk rejections"),
        &["reason"],
    )
    .unwrap();
    REGISTRY.register(Box::new(c.clone())).ok();
    c
});

pub static FAILED_HEDGES: Lazy<IntCounter> = Lazy::new(|| {
    let c = IntCounter::new("arbbot_exec_failed_hedges_total", "Detected failed hedges").unwrap();
    REGISTRY.register(Box::new(c.clone())).ok();
    c
});

pub static PAPER_FILL_LATENCY: Lazy<Histogram> = Lazy::new(|| {
    let h = Histogram::with_opts(HistogramOpts::new(
        "arbbot_exec_paper_fill_latency_seconds",
        "Paper fill simulation latency",
    ))
    .unwrap();
    REGISTRY.register(Box::new(h.clone())).ok();
    h
});

pub static RECON_DELTA: Lazy<Histogram> = Lazy::new(|| {
    let h = Histogram::with_opts(
        HistogramOpts::new("arbbot_exec_reconciliation_delta", "Expected vs simulated fill delta")
            .buckets(vec![0.0, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0, 5.0]),
    )
    .unwrap();
    REGISTRY.register(Box::new(h.clone())).ok();
    h
});

pub fn gather() -> String {
    use prometheus::Encoder;
    let encoder = prometheus::TextEncoder::new();
    let mut buf = Vec::new();
    encoder.encode(&REGISTRY.gather(), &mut buf).ok();
    String::from_utf8(buf).unwrap_or_default()
}
