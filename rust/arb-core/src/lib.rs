//! arb-core: latency-critical arbitrage math.
//!
//! This crate is the *single* implementation of VWAP / slippage / arbitrage-edge
//! math. It is linked directly by the Rust `execution-engine` and exposed to
//! Python (detector + backtest) via PyO3, so backtest and live(-paper) can never
//! disagree on the numbers.

#[derive(Clone, Copy, Debug)]
pub struct Level {
    pub price: f64,
    pub size: f64,
}

/// Result of walking a book to fill `target_size`.
#[derive(Clone, Copy, Debug)]
pub struct FillResult {
    pub vwap: f64,
    pub fill_cost: f64,
    pub filled_size: f64,
    pub slippage: f64,
    pub remaining_liquidity: f64,
    pub fully_filled: bool,
}

/// Walk `levels` (best price first) consuming up to `target_size`.
///
/// For a BUY we consume asks ascending; the caller is responsible for passing
/// levels already sorted best-first.
pub fn walk_book(levels: &[Level], target_size: f64) -> FillResult {
    let mut remaining = target_size;
    let mut cost = 0.0;
    let mut filled = 0.0;
    let mut total_liquidity = 0.0;
    let best = levels.first().map(|l| l.price).unwrap_or(0.0);

    for lvl in levels {
        total_liquidity += lvl.size;
        if remaining > 0.0 {
            let take = remaining.min(lvl.size);
            cost += take * lvl.price;
            filled += take;
            remaining -= take;
        }
    }

    let vwap = if filled > 0.0 { cost / filled } else { 0.0 };
    let slippage = if filled > 0.0 { vwap - best } else { 0.0 };
    let remaining_liquidity = (total_liquidity - filled).max(0.0);

    FillResult {
        vwap,
        fill_cost: cost,
        filled_size: filled,
        slippage,
        remaining_liquidity,
        fully_filled: remaining <= 1e-9,
    }
}

/// Result of a complementary binary arbitrage (buy YES on one venue, NO on the
/// other). Guaranteed payout per matched pair is exactly 1.0.
#[derive(Clone, Copy, Debug)]
pub struct ArbResult {
    pub gross_edge: f64,
    pub fee_adj_edge: f64,
    pub slippage_adj_edge: f64,
    pub net_edge: f64,
    pub vwap_yes: f64,
    pub vwap_no: f64,
    pub fillable_size: f64,
    pub fillable: bool,
}

/// Compute the edge for buying YES (from `yes_asks`) and NO (from `no_asks`) for
/// `target_size` contracts, net of per-leg fees (as a fraction of notional).
pub fn complementary_arb(
    yes_asks: &[Level],
    no_asks: &[Level],
    target_size: f64,
    fee_yes: f64,
    fee_no: f64,
) -> ArbResult {
    let best_yes = yes_asks.first().map(|l| l.price).unwrap_or(1.0);
    let best_no = no_asks.first().map(|l| l.price).unwrap_or(1.0);

    let fy = walk_book(yes_asks, target_size);
    let fn_ = walk_book(no_asks, target_size);

    let gross_edge = 1.0 - (best_yes + best_no);
    let fee_adj_edge = gross_edge - (fee_yes + fee_no);
    let slippage_adj_edge = 1.0 - (fy.vwap + fn_.vwap);
    let net_edge = 1.0 - (fy.vwap + fn_.vwap) - (fee_yes + fee_no);

    let fillable_size = fy.filled_size.min(fn_.filled_size);
    let fillable = fy.fully_filled && fn_.fully_filled;

    ArbResult {
        gross_edge,
        fee_adj_edge,
        slippage_adj_edge,
        net_edge,
        vwap_yes: fy.vwap,
        vwap_no: fn_.vwap,
        fillable_size,
        fillable,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn vwap_simple() {
        let lv = [Level { price: 0.40, size: 50.0 }, Level { price: 0.42, size: 100.0 }];
        let r = walk_book(&lv, 100.0);
        // 50 @ 0.40 + 50 @ 0.42 = 41.0 / 100 = 0.41
        assert!((r.vwap - 0.41).abs() < 1e-9);
        assert!(r.fully_filled);
        assert!((r.remaining_liquidity - 50.0).abs() < 1e-9);
    }

    #[test]
    fn arb_positive() {
        let yes = [Level { price: 0.40, size: 1000.0 }];
        let no = [Level { price: 0.55, size: 1000.0 }];
        let r = complementary_arb(&yes, &no, 100.0, 0.0, 0.0);
        // 1 - (0.40 + 0.55) = 0.05
        assert!((r.gross_edge - 0.05).abs() < 1e-9);
        assert!((r.net_edge - 0.05).abs() < 1e-9);
        assert!(r.fillable);
    }

    #[test]
    fn arb_not_fillable() {
        let yes = [Level { price: 0.40, size: 10.0 }];
        let no = [Level { price: 0.55, size: 1000.0 }];
        let r = complementary_arb(&yes, &no, 100.0, 0.0, 0.0);
        assert!(!r.fillable);
        assert!((r.fillable_size - 10.0).abs() < 1e-9);
    }
}

#[cfg(feature = "python")]
mod py {
    use super::*;
    use pyo3::prelude::*;
    use pyo3::types::PyDict;

    fn to_levels(raw: Vec<(f64, f64)>) -> Vec<Level> {
        raw.into_iter().map(|(price, size)| Level { price, size }).collect()
    }

    /// walk_book(levels, target_size) -> dict
    #[pyfunction]
    fn walk_book_py(py: Python<'_>, levels: Vec<(f64, f64)>, target_size: f64) -> PyResult<Py<PyDict>> {
        let r = walk_book(&to_levels(levels), target_size);
        let d = PyDict::new_bound(py);
        d.set_item("vwap", r.vwap)?;
        d.set_item("fill_cost", r.fill_cost)?;
        d.set_item("filled_size", r.filled_size)?;
        d.set_item("slippage", r.slippage)?;
        d.set_item("remaining_liquidity", r.remaining_liquidity)?;
        d.set_item("fully_filled", r.fully_filled)?;
        Ok(d.into())
    }

    /// complementary_arb(yes_asks, no_asks, target_size, fee_yes, fee_no) -> dict
    #[pyfunction]
    fn complementary_arb_py(
        py: Python<'_>,
        yes_asks: Vec<(f64, f64)>,
        no_asks: Vec<(f64, f64)>,
        target_size: f64,
        fee_yes: f64,
        fee_no: f64,
    ) -> PyResult<Py<PyDict>> {
        let r = complementary_arb(
            &to_levels(yes_asks),
            &to_levels(no_asks),
            target_size,
            fee_yes,
            fee_no,
        );
        let d = PyDict::new_bound(py);
        d.set_item("gross_edge", r.gross_edge)?;
        d.set_item("fee_adj_edge", r.fee_adj_edge)?;
        d.set_item("slippage_adj_edge", r.slippage_adj_edge)?;
        d.set_item("net_edge", r.net_edge)?;
        d.set_item("vwap_yes", r.vwap_yes)?;
        d.set_item("vwap_no", r.vwap_no)?;
        d.set_item("fillable_size", r.fillable_size)?;
        d.set_item("fillable", r.fillable)?;
        Ok(d.into())
    }

    #[pymodule]
    fn arb_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
        m.add_function(wrap_pyfunction!(walk_book_py, m)?)?;
        m.add_function(wrap_pyfunction!(complementary_arb_py, m)?)?;
        m.add("__doc__", "Latency-critical arbitrage math shared by detector, backtest, and execution.")?;
        Ok(())
    }
}
