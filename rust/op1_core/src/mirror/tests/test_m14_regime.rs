//! MIRROR of `tests/test_m14_regime.py`.
//! M14: regime detection must not be silently disabled by one missing optional column.
//! 
//! Research + comparison: `plans/m14-regime-detector-plan.md`. Donors: `hmmlearn` 0.3.3
//! (`GaussianHMM`) and `ruptures` (PELT).
//! 
//! ## The defect (measured before the fix)
//! 
//! ```
//! WITH volatility_21d     ->  hmm fitted=True   distinct regime_hmm=2
//! WITHOUT volatility_21d  ->  hmm fitted=False  distinct regime_hmm=0
//!         error='Insufficient observations for HMM (0 < 60) -- skipping'
//! ```
//! 
//! 400 rows, 400 valid returns, 0 usable rows reported. Cause: a missing optional column became
//! `np.full(n, nan)`, and the conjunction mask `~isnan(X).any(axis=1)` then eliminated every row.
//! `hmmlearn` genuinely rejects NaN (measured: `ValueError: Input contains NaN`), so dropping rows
//! is right — dropping ALL of them and then blaming the data is not.
//! 
//! ## A second defect exposed by fixing the first
//! 
//! The orchestrator recomputed `valid_ret & ~isnan(volatility)` in TWO places to align the HMM
//! output. On the returns-only path that mask is empty, so a *successful* degraded fit failed to
//! align ("HMM output length mismatch (400 vs 0 valid)") and raised IndexError. Fixing only the
//! first site left the second live — recorded because that is exactly how a partial repair
//! masks itself.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Two regimes by construction: 10x volatility step at the midpoint.
/// python: def _planted(n, seed)
pub fn r__planted() -> pyo3::PyResult<()> { todo!("port tests/test_m14_regime.py::_planted") }

/// python: def _cache(ret, idx, with_vol)
pub fn r__cache() -> pyo3::PyResult<()> { todo!("port tests/test_m14_regime.py::_cache") }

/// THE defect. Before the fix: fitted=False, 0 regimes, "insufficient observations".
/// python: def test_hmm_fits_without_the_optional_volatility_column()
pub fn r_test_hmm_fits_without_the_optional_volatility_column() -> pyo3::PyResult<()> { todo!("port tests/test_m14_regime.py::test_hmm_fits_without_the_optional_volatility_column") }

/// Non-regression: with the column present the behaviour must not change.
/// python: def test_hmm_still_uses_volatility_when_present()
pub fn r_test_hmm_still_uses_volatility_when_present() -> pyo3::PyResult<()> { todo!("port tests/test_m14_regime.py::test_hmm_still_uses_volatility_when_present") }

/// The alignment bug: a successful degraded fit must still map labels onto the cache.
/// python: def test_regime_labels_are_assigned_on_both_paths()
pub fn r_test_regime_labels_are_assigned_on_both_paths() -> pyo3::PyResult<()> { todo!("port tests/test_m14_regime.py::test_regime_labels_are_assigned_on_both_paths") }

/// Too few returns is a real refusal -- and the message must name the input that was short.
/// python: def test_genuine_shortage_refuses_and_names_the_cause()
pub fn r_test_genuine_shortage_refuses_and_names_the_cause() -> pyo3::PyResult<()> { todo!("port tests/test_m14_regime.py::test_genuine_shortage_refuses_and_names_the_cause") }

