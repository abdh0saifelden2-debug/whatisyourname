//! MIRROR of `tests/test_return_metrics_convention.py`.
//! Return metrics: one accumulation convention, one annualisation source (O1/O2).
//! 
//! Research: `plans/output-reporting-expert-research.md`. The donor structure is Qlib's
//! `contrib/evaluate.py:risk_analysis(r, N=None, freq="day", mode="sum"|"product")`,
//! which returns exactly five metrics and makes the accumulation convention an
//! **explicit parameter**. Qlib's own docstring says why: *"Qlib tries to cumulate
//! returns by summation instead of production to avoid the cumulated curve being
//! skewed exponentially."*
//! 
//! Two defects this file pins, both measured in `profile_builder._build_historical_section`:
//! 
//! **O1 — mixed conventions in one ratio.** The old code computed
//! 
//!     annualised_return = (1 + total_return) ** (1/years) - 1   # geometric
//!     annualised_vol    = daily_returns.std() * 252 ** 0.5      # arithmetic
//!     sharpe            = annualised_return / annualised_vol
//! 
//! A geometric numerator over an arithmetic denominator is not any standard Sharpe.
//! The fix parameterises `mode` and derives both legs from it.
//! 
//! **O2 — annualisation bypassed the repo's existing registry.** Measured across
//! `operator1/` (excluding `freq_constants.py`): 8 hardcoded `sqrt(252)`-style sites in
//! 5 files, **none** of which imported `freq_constants`. Under a weekly run that
//! annualises weekly sigma by sqrt(252) instead of sqrt(52) — off by
//! `sqrt(252/52) ~ 2.2x`. `get_vol_annualization()` already existed for this.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _cache(periods, seed)
pub fn r__cache() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::_cache") }

/// The non-destruction guarantee for the *default*.
/// python: def test_product_mode_reproduces_the_previous_formulas()
pub fn r_test_product_mode_reproduces_the_previous_formulas() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_product_mode_reproduces_the_previous_formulas") }

/// The defect O1 exists for: the ratio must be return/mode-consistent vol.
/// python: def test_sharpe_legs_come_from_the_same_convention()
pub fn r_test_sharpe_legs_come_from_the_same_convention() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_sharpe_legs_come_from_the_same_convention") }

/// If `mode` were ignored, this test's premise would be false.
/// python: def test_the_two_modes_actually_differ()
pub fn r_test_the_two_modes_actually_differ() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_the_two_modes_actually_differ") }

/// A third spelling must not silently fall back to one of the two.
/// python: def test_unknown_mode_is_rejected()
pub fn r_test_unknown_mode_is_rejected() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_unknown_mode_is_rejected") }

/// The measured consequence of the bypass: a 2.2x error at weekly frequency.
/// python: def test_weekly_run_annualises_by_52_not_252()
pub fn r_test_weekly_run_annualises_by_52_not_252() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_weekly_run_annualises_by_52_not_252") }

/// `freq_constants` must remain the single definition, not be duplicated again.
/// python: def test_registry_is_the_only_source_of_the_annualisation_factor()
pub fn r_test_registry_is_the_only_source_of_the_annualisation_factor() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_registry_is_the_only_source_of_the_annualisation_factor") }

/// Guard the registry the fix depends on.
/// python: def test_periods_per_year_registry_is_frequency_aware(freq, expected)
pub fn r_test_periods_per_year_registry_is_frequency_aware() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_periods_per_year_registry_is_frequency_aware") }

/// The defect was 8 sites in 5 files, 0 of them importing `freq_constants`.
/// python: def test_no_sqrt_252_bypass_remains_in_operator1()
pub fn r_test_no_sqrt_252_bypass_remains_in_operator1() -> pyo3::PyResult<()> { todo!("port tests/test_return_metrics_convention.py::test_no_sqrt_252_bypass_remains_in_operator1") }

