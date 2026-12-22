//! MIRROR of `tests/test_prediction_accuracy_fixes.py`.
//! The three prediction-accuracy fixes, plus the crash they exposed — none had a test.
//! 
//! The plan (`plans/fix-prediction-accuracy-ath-momentum-bias-long-horizon-intervals-hmm-regime-
//! shift.md`) lists three fixes that were all implemented in `forecasting.py` /
//! `prediction_aggregator.py`, and its verification step is:
//! 
//!     - [ ] Verify: import check passes
//! 
//! An import check cannot observe any of the three behaviours, and a repository-wide search found
//! **no test** mentioning `anchoring_52w_high`, `_mom_weight`, or `_regime_dampen`. So all three
//! were live-and-unverified. Writing these tests immediately found a fourth problem:
//! 
//! **R41 — a latent `UnboundLocalError`.** `max_horizon` was bound only inside
//! `if has_returns:` (`"return_1d" in cache.columns`) but used unconditionally in the per-variable
//! ETS path. Any cache without `return_1d` crashed `run_forecasting` outright for every variable.
//! The committed cache HAS `return_1d`, which is why the documented runs never showed it.
//! 
//! What each fix is supposed to do, and what is asserted here:
//! 
//! * **Fix 1 (adaptive momentum at ATH)** — the momentum blend weight was a fixed 0.30. Near a
//!   52-week high, trailing momentum is positive *by construction*, so a fixed weight imports
//!   upward bias. The weight now decays to a 0.05 floor as `anchoring_52w_high` rises past 0.85.
//!   Asserted by comparing the produced forecast at a high anchor against a mid-range one, so the
//!   test fails if the weight is constant again.
//! * **Fix 2 (MC percentile override for 21d+)** — covered by `tests/test_interval_invariants.py`,
//!   which found the real inversion (R39) that this plan's own clip introduced. Not duplicated here;
//!   the hand-off is noted so the coverage is not double-counted.
//! * **Fix 3 (regime-shift dampening)** — a regime shift is dampened near a 52-week high (mean
//!   reversion is likelier at extremes) and when the Hurst exponent says the series is
//!   mean-reverting. Asserted structurally, because the shift magnitude is internal.
//! 
//! The tests deliberately drive `run_forecasting` — the real entry point — rather than a helper, so
//! a regression anywhere in the chain that feeds these branches is caught.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A deterministic price frame.
/// python: def _frame(rows, anchor, seed, with_returns)
pub fn r__frame() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::_frame") }

/// python: def _forecast(frame, variable)
pub fn r__forecast() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::_forecast") }

/// The regression for R41: this raised `UnboundLocalError` before the fix.
/// python: def test_run_forecasting_survives_a_cache_without_return_1d()
pub fn r_test_run_forecasting_survives_a_cache_without_return_1d() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_run_forecasting_survives_a_cache_without_return_1d") }

/// The path that always worked must keep working — the fix must not divert it.
/// python: def test_the_returns_present_case_still_produces_every_horizon()
pub fn r_test_the_returns_present_case_still_produces_every_horizon() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_the_returns_present_case_still_produces_every_horizon") }

/// Pin the value the ETS path uses, so a horizon change cannot silently truncate it.
/// python: def test_max_horizon_is_the_longest_declared_horizon()
pub fn r_test_max_horizon_is_the_longest_declared_horizon() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_max_horizon_is_the_longest_declared_horizon") }

/// At the high, the blend must pull the forecast DOWN relative to a mid-range anchor.
/// python: def test_momentum_weight_decays_at_a_52_week_high()
pub fn r_test_momentum_weight_decays_at_a_52_week_high() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_momentum_weight_decays_at_a_52_week_high") }

/// `anchoring_52w_high` is optional; its absence must fall back, not fail.
/// python: def test_an_absent_anchor_column_does_not_crash_and_uses_the_base_weight()
pub fn r_test_an_absent_anchor_column_does_not_crash_and_uses_the_base_weight() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_an_absent_anchor_column_does_not_crash_and_uses_the_base_weight") }

/// Structural check for Fix 3, which has no observable scalar in the public API.
/// python: def test_regime_dampening_is_present_and_reachable()
pub fn r_test_regime_dampening_is_present_and_reachable() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_regime_dampening_is_present_and_reachable") }

/// `hurst < 0.45` multiplies the dampener again; it must never amplify.
/// python: def test_a_mean_reverting_hurst_below_threshold_does_not_widen_the_forecast()
pub fn r_test_a_mean_reverting_hurst_below_threshold_does_not_widen_the_forecast() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_a_mean_reverting_hurst_below_threshold_does_not_widen_the_forecast") }

/// Both fixes read the LAST row of their columns; a short series must not change that.
/// python: def test_the_fixes_do_not_depend_on_series_length(rows)
pub fn r_test_the_fixes_do_not_depend_on_series_length() -> pyo3::PyResult<()> { todo!("port tests/test_prediction_accuracy_fixes.py::test_the_fixes_do_not_depend_on_series_length") }

