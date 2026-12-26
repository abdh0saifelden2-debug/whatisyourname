//! MIRROR of `tests/test_evt_tail_probability.py`.
//! The fitted GPD is finally read — and as an analytic tail, not as replacement draws (R17/F32).
//! 
//! What was wrong
//! --------------
//! `genpareto.fit()` ran for every regime and its result was stored in
//! `RegimeDistribution.evt_{xi,scale,threshold,fitted}` and **read by nothing**: 4 declarations,
//! 4 writes, 0 reads, measured repo-wide. The fit site's own comment said the purpose was "more
//! accurate crisis probability estimation".
//! 
//! What the plan got wrong, and the measurement that caught it
//! -----------------------------------------------------------
//! `plans/evt-tail-wiring-plan.md` PART 2 proposed replacing sub-threshold *draws* with GPD draws.
//! That was implemented as an experiment **before** touching production and refuted:
//! 
//! | sampler | P(r<−0.05) | P(r<−0.07) | mean abs quantile error |
//! |---|---|---|---|
//! | student-t (current) | 0.00787 | 0.00199 | 0.007390 |
//! | replace draws with GPD draws | 0.00971 | 0.00228 | **0.009601 — worse** |
//! | empirical truth | 0.00476 | 0.00119 | 0 |
//! 
//! Replacing draws is worse because the *count* of tail draws still comes from the too-heavy body.
//! McNeil-Frey's actual use of the fit is **analytic**::
//! 
//!     P(r < x) = p_exc * (1 + xi*(thr - x)/scale)^(-1/xi)      for x < thr
//! 
//! and that is 5.4x closer to the empirical tail than the fitted student-t, which overstates the
//! crisis probability by 44-73%.
//! 
//! `_reference_tail_probability` below is that hand-written formula kept as the oracle: the
//! implementation is checked against the definition, not against a remembered constant.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Fit the POT model the way `run_monte_carlo` does, and return its inputs.
/// python: def _fit_gpd(ret)
pub fn r__fit_gpd() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::_fit_gpd") }

/// McNeil & Frey (2000) POT tail probability — the definition, written out.
/// python: def _reference_tail_probability(p, x)
pub fn r__reference_tail_probability() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::_reference_tail_probability") }

/// A regime whose tail is heavier than a fitted student-t assumes.
/// python: def _contaminated()
pub fn r__contaminated() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::_contaminated") }

/// python: def _fitted(ret)
pub fn r__fitted() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::_fitted") }

/// The implementation must equal the hand-written McNeil-Frey formula.
/// python: def test_tail_probability_matches_the_definition(x)
pub fn r_test_tail_probability_matches_the_definition() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_tail_probability_matches_the_definition") }

/// The whole justification: this form must be CLOSER to the empirical tail than student-t.
/// python: def test_tail_probability_beats_the_fitted_student_t()
pub fn r_test_tail_probability_beats_the_fitted_student_t() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_tail_probability_beats_the_fitted_student_t") }

/// Pin the refutation: the draws approach the plan proposed is WORSE than student-t.
/// python: def test_replacement_draws_would_have_been_worse()
pub fn r_test_replacement_draws_would_have_been_worse() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_replacement_draws_would_have_been_worse") }

/// `None` means "no fit", and must not be confused with a probability of zero.
/// python: def test_not_fitted_returns_none_not_zero()
pub fn r_test_not_fitted_returns_none_not_zero() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_not_fitted_returns_none_not_zero") }

/// At or above the threshold the GPD carries no information about the body.
/// python: def test_above_the_threshold_returns_none()
pub fn r_test_above_the_threshold_returns_none() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_above_the_threshold_returns_none") }

/// With xi<0 the loss support ends at ``thr + scale/xi``; beyond that the probability is 0.
/// python: def test_a_bounded_tail_returns_zero_where_its_support_has_ended()
pub fn r_test_a_bounded_tail_returns_zero_where_its_support_has_ended() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_a_bounded_tail_returns_zero_where_its_support_has_ended") }

/// The bounded/unbounded distinction is what makes a 0.0 readable.
/// python: def test_regime_is_bounded_flags_the_xi_sign()
pub fn r_test_regime_is_bounded_flags_the_xi_sign() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_regime_is_bounded_flags_the_xi_sign") }

/// xi -> 0 is the exponential tail; the formula divides by xi, so it needs its own branch.
/// python: def test_the_exponential_limit_is_handled()
pub fn r_test_the_exponential_limit_is_handled() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_the_exponential_limit_is_handled") }

/// A non-positive scale cannot define a distribution; the caller must be told, not given a number.
/// python: def test_degenerate_scale_returns_none()
pub fn r_test_degenerate_scale_returns_none() -> pyo3::PyResult<()> { todo!("port tests/test_evt_tail_probability.py::test_degenerate_scale_returns_none") }

