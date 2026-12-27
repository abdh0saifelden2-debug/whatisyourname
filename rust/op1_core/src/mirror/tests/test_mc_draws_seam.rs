//! MIRROR of `tests/test_mc_draws_seam.py`.
//! The Monte Carlo draws seam must be reachable, and its rewrite must be exact.
//! 
//! F24 in `RESEARCH_STATE.md`. The tf-quant-finance borrowing was **built but never
//! connected**: `generate_normal_draws` and `generate_qmc_normal_draws` both existed
//! and were tested, but `grep` found no production caller — the only reference was
//! `tests/test_qmc_draws.py`. `simulate_return_paths` accepted a `normal_draws`
//! argument and validated its shape, but its fallback branch called
//! `rng.normal(_z_means, _z_stds)` directly, bypassing the very helper it was
//! extracted for.
//! 
//! So the three capabilities the seam exists to make expressible — quasi-random
//! draws, common random numbers across runs, a fixed draw under test — were reachable
//! only from a test file. Two of the plan's three claims were real (the prefix-sum
//! identity, the sampling/valuation separation); this one was decoration.
//! 
//! The fix has two parts:
//! 
//! 1. The fallback calls `generate_normal_draws`. This must be **arithmetically
//!    equivalent** to the inline `rng.normal(means, stds)` it replaces, and the test
//!    below proves it is: same seed, identical output.
//! 2. A `draws_factory` is threaded through, so a caller can supply a draw *scheme*
//!    rather than a pre-made array. That distinction is load-bearing, not cosmetic:
//!    `effective_n` is halved under antithetic variates and the nominal/importance
//!    calls use different path counts, so one array cannot serve both.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _dists()
pub fn r__dists() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::_dists") }

/// Before the fix this failed: the seam had no production caller.
/// python: def test_the_fallback_calls_the_generator()
pub fn r_test_the_fallback_calls_the_generator() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_the_fallback_calls_the_generator") }

/// `generate_normal_draws` is the default path, so it must be called internally.
/// python: def test_the_pseudo_random_generator_has_an_internal_caller()
pub fn r_test_the_pseudo_random_generator_has_an_internal_caller() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_the_pseudo_random_generator_has_an_internal_caller") }

/// `generate_qmc_normal_draws` has NO internal caller, by design.
/// python: def test_the_qmc_generator_is_reachable_through_the_seam()
pub fn r_test_the_qmc_generator_is_reachable_through_the_seam() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_the_qmc_generator_is_reachable_through_the_seam") }

/// A caller must be able to ask for a scheme without editing the sampler.
/// python: def test_run_simulation_exposes_the_seam()
pub fn r_test_run_simulation_exposes_the_seam() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_run_simulation_exposes_the_seam") }

/// Same seed, same draws: the fallback rewrite is arithmetically exact.
/// python: def test_factory_draws_match_the_default_exactly()
pub fn r_test_factory_draws_match_the_default_exactly() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_factory_draws_match_the_default_exactly") }

/// The capability the seam exists for: a different draw scheme, same process.
/// python: def test_qmc_draws_are_accepted_and_equivalent_in_distribution()
pub fn r_test_qmc_draws_are_accepted_and_equivalent_in_distribution() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_qmc_draws_are_accepted_and_equivalent_in_distribution") }

/// QMC determinism is a property of the DRAWS, not of the whole simulation.
/// python: def test_qmc_draws_themselves_are_deterministic()
pub fn r_test_qmc_draws_themselves_are_deterministic() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_qmc_draws_themselves_are_deterministic") }

/// `effective_n` depends on antithetic, so a pre-made array cannot serve both.
/// python: def test_factory_is_called_with_the_shape_the_call_needs()
pub fn r_test_factory_is_called_with_the_shape_the_call_needs() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_factory_is_called_with_the_shape_the_call_needs") }

/// A mis-shaped scheme must fail loudly, not silently broadcast.
/// python: def test_factory_wrong_shape_is_rejected()
pub fn r_test_factory_wrong_shape_is_rejected() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_factory_wrong_shape_is_rejected") }

/// The existing `normal_draws` path keeps working -- it is a public parameter.
/// python: def test_explicit_array_still_takes_precedence()
pub fn r_test_explicit_array_still_takes_precedence() -> pyo3::PyResult<()> { todo!("port tests/test_mc_draws_seam.py::test_explicit_array_still_takes_precedence") }

