//! MIRROR of `tests/test_half_life_decay.py`.
//! R103: a `half_life_days` argument must produce a true half-life.
//! 
//! Three implementations of the same stated formula existed in this codebase:
//! 
//!     w(tau) ~ exp(-delta_t / half_life) * similarity(regime(tau), regime(t))
//! 
//! Two of them computed `exp(-d/H)`, which is a TIME CONSTANT whose true half-life is
//! `0.693*H`; one computed `exp(-ln2*d/H)`, a real half-life. Consequences measured:
//! 
//!   * `compute_regime_sample_weights` vs `compute_regime_training_weights` on identical
//!     inputs: max abs difference **1.7e-3**, oldest-day ratio **0.72** -- same formula
//!     string, different numbers.
//!   * the live burn-out path commented "half-life = 63 trading days" while using
//!     `exp(-d/63)`, leaving **0.368 rather than 0.5** after 63 days (true half-life
//!     **43.7 days**), i.e. it trusted ~1.6x more history than the comment promised.
//! 
//! The tests below fail against the pre-fix decay.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _uniform(n)
pub fn r__uniform() -> pyo3::PyResult<()> { todo!("port tests/test_half_life_decay.py::_uniform") }

/// The defining property: w(H) / w(0) == 0.5, not 1/e.
/// python: def test_weight_actually_halves_at_the_stated_half_life()
pub fn r_test_weight_actually_halves_at_the_stated_half_life() -> pyo3::PyResult<()> { todo!("port tests/test_half_life_decay.py::test_weight_actually_halves_at_the_stated_half_life") }

/// They state the same formula; they must return the same numbers.
/// python: def test_the_two_implementations_agree_on_identical_inputs()
pub fn r_test_the_two_implementations_agree_on_identical_inputs() -> pyo3::PyResult<()> { todo!("port tests/test_half_life_decay.py::test_the_two_implementations_agree_on_identical_inputs") }

/// Precondition for both: a proper weighted sample.
/// python: def test_weights_are_normalised_and_ordered()
pub fn r_test_weights_are_normalised_and_ordered() -> pyo3::PyResult<()> { todo!("port tests/test_half_life_decay.py::test_weights_are_normalised_and_ordered") }

/// `decay_halflife` is documented as "Half-life (in days)"; the weight must halve.
/// python: def test_recency_weighted_rmse_halves_at_its_half_life()
pub fn r_test_recency_weighted_rmse_halves_at_its_half_life() -> pyo3::PyResult<()> { todo!("port tests/test_half_life_decay.py::test_recency_weighted_rmse_halves_at_its_half_life") }

/// `alpha = 1 - exp(-ln2*d/H)` must be 0.5 at d == H, not 0.632.
/// python: def test_survival_blend_reaches_half_at_its_halflife()
pub fn r_test_survival_blend_reaches_half_at_its_halflife() -> pyo3::PyResult<()> { todo!("port tests/test_half_life_decay.py::test_survival_blend_reaches_half_at_its_halflife") }

/// R104: two modules carried identical copies of the same rule.
/// python: def test_annualize_rule_has_one_source_of_truth()
pub fn r_test_annualize_rule_has_one_source_of_truth() -> pyo3::PyResult<()> { todo!("port tests/test_half_life_decay.py::test_annualize_rule_has_one_source_of_truth") }

