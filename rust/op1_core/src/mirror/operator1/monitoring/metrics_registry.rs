//! MIRROR of `operator1/monitoring/metrics_registry.py`.
//! One vocabulary for analysis metrics — Qlib's `risk_analysis` precedent, applied wider.
//! 
//! Ported *principle* from `microsoft/qlib/contrib/evaluate.py::risk_analysis`, which owns
//! the metric definitions in **one** function and makes the convention an explicit
//! parameter. Its lesson for a repo with several analysis layers: if the same quantity can
//! be computed in more than one place, eventually it *will* be, and the two will disagree.
//! 
//! ## The drift this exists to stop (measured, not hypothesised)
//! 
//! The same concepts already carry different names in different layers:
//! 
//! | concept | ledger | Qlib | report/profile |
//! |---|---|---|---|
//! | mean IC | ``ic_mean`` | ``IC`` | — |
//! | IC stability | ``icir`` | ``ICIR`` | — |
//! | risk-adjusted return | — | ``information_ratio`` | ``sharpe_ratio`` |
//! | annualised return | — | ``annualized_return`` | ``return_annualized`` |
//! 
//! **[D] No published key is renamed.** Renaming ``sharpe_ratio`` would break the
//! dashboard and every saved metrics file for cosmetics. Instead the registry records the
//! Qlib alias, so a future boundary can map names without a breaking change.
//! 
//! ## What "the vocabulary" means here
//! 
//! ``_bucket`` in ``prediction_ledger`` is where the accuracy metrics are actually
//! computed, and its key set is the real vocabulary. The entries below were **derived from
//! a live ``_bucket`` call**, not typed by hand — the plan
//! (``plans/o6-o7-analysis-record-and-metrics-registry-plan.md`` Pass 4) flagged that a
//! hand-written list would drift from reality on day one. ``tests/test_metrics_registry.py``
//! re-derives the set and fails if a new metric appears without an entry.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// One analysis metric, described once and referenced everywhere.
pub struct MetricSpec {
    // TODO: fields from the Python implementation
}

/// Return the spec for ``name``, or ``None`` when it is not registered.
/// python: def describe(name)
pub fn r_describe() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/metrics_registry.py::describe") }

/// The names ``_bucket`` is expected to emit.
/// python: def bucket_metric_names()
pub fn r_bucket_metric_names() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/metrics_registry.py::bucket_metric_names") }

/// Names present in ``names`` but absent from the registry.
/// python: def unregistered(names)
pub fn r_unregistered() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/metrics_registry.py::unregistered") }

/// Metric names that require adequate real-observation support to be meaningful.
/// python: def support_gated()
pub fn r_support_gated() -> pyo3::PyResult<()> { todo!("port operator1/monitoring/metrics_registry.py::support_gated") }

