//! MIRROR of `tests/test_model_probe.py`.
//! Tests that each model is usable as a standalone calculator.
//! 
//! The point of these tests is reliability: they establish that a model can be
//! called on its own, that a fixed seed makes it reproducible, and that its output
//! stays in a sane range. They are deliberately not snapshots of exact numbers --
//! a snapshot would break on every legitimate model change and teach nothing.
//! 
//! Two questions are kept separate:
//! 
//! * **Determinism** -- same input + same seed gives the same result. This must
//!   hold for every model, or no regression test built on it can be trusted.
//! * **Seed sensitivity** -- a *different* seed gives a different result. True for
//!   stochastic estimators; false for deterministic ones. Both are correct.
//! 
//! The models are addressed through ``operator1.model_probe`` so the test does not
//! have to know each model's arity or return type.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Every registered model can be called on its own and returns something.
/// python: def test_model_runs_standalone(name)
pub fn r_test_model_runs_standalone() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_model_runs_standalone") }

/// Same input and same seed produce the same output.
/// python: def test_model_is_reproducible(name)
pub fn r_test_model_is_reproducible() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_model_is_reproducible") }

/// The recorded seed-sensitivity table matches observed behaviour.
/// python: def test_seed_sensitivity_matches_recorded_truth(name)
pub fn r_test_seed_sensitivity_matches_recorded_truth() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_seed_sensitivity_matches_recorded_truth") }

/// Series-taking models work on a bare ndarray, no cache required.
/// python: def test_series_models_accept_a_plain_array(name)
pub fn r_test_series_models_accept_a_plain_array() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_series_models_accept_a_plain_array") }

/// A stochastic model must actually vary with the seed.
/// python: def test_different_seeds_sample_different_scenarios()
pub fn r_test_different_seeds_sample_different_scenarios() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_different_seeds_sample_different_scenarios") }

/// The sensitivity table cannot name a model the harness cannot run.
/// python: def test_sensitive_models_are_a_subset_of_probeable()
pub fn r_test_sensitive_models_are_a_subset_of_probeable() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_sensitive_models_are_a_subset_of_probeable") }

/// The statefulness table cannot name a model the harness cannot run.
/// python: def test_stateful_models_are_a_subset_of_probeable()
pub fn r_test_stateful_models_are_a_subset_of_probeable() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_stateful_models_are_a_subset_of_probeable") }

/// State and randomness are different failure modes with different fixes.
/// python: def test_stateful_and_seed_sensitive_are_disjoint()
pub fn r_test_stateful_and_seed_sensitive_are_disjoint() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_stateful_and_seed_sensitive_are_disjoint") }

/// A PID bank accumulates its integral term; that is the intended behaviour.
/// python: def test_pid_is_stateful_by_design_not_random()
pub fn r_test_pid_is_stateful_by_design_not_random() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_pid_is_stateful_by_design_not_random") }

/// Models that build their own inputs accept data=None.
/// python: def test_no_input_models_need_no_data()
pub fn r_test_no_input_models_need_no_data() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_no_input_models_need_no_data") }

/// The default seed is a fixed, documented value, not a moving target.
/// python: def test_default_seed_is_stable()
pub fn r_test_default_seed_is_stable() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_default_seed_is_stable") }

/// The fingerprint compares content, not object identity.
/// python: def test_oracle_ignores_identity_and_ordering()
pub fn r_test_oracle_ignores_identity_and_ordering() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_oracle_ignores_identity_and_ordering") }

/// A tiny numeric change must change the fingerprint.
/// python: def test_oracle_detects_small_numeric_changes()
pub fn r_test_oracle_detects_small_numeric_changes() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_oracle_detects_small_numeric_changes") }

/// A fallback result must be distinguishable from a real one.
/// python: def test_used_fallback_detects_the_torch_degradation()
pub fn r_test_used_fallback_detects_the_torch_degradation() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_used_fallback_detects_the_torch_degradation") }

/// Models that always run for real must not be flagged.
/// python: def test_used_fallback_is_empty_for_a_genuine_model()
pub fn r_test_used_fallback_is_empty_for_a_genuine_model() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_used_fallback_is_empty_for_a_genuine_model") }

/// The torch models are registered even though the laptop cannot run them.
/// python: def test_registry_includes_the_models_that_need_torch()
pub fn r_test_registry_includes_the_models_that_need_torch() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_registry_includes_the_models_that_need_torch") }

/// SLOW is a scheduling hint for the CLI, not an exclusion list.
/// python: def test_slow_models_are_still_registered()
pub fn r_test_slow_models_are_still_registered() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_slow_models_are_still_registered") }

/// A false fallback is as bad as a missed one: it hides real results.
/// python: def test_fallback_detection_does_not_flag_healthy_models()
pub fn r_test_fallback_detection_does_not_flag_healthy_models() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_fallback_detection_does_not_flag_healthy_models") }

/// Narrowing the detector must not lose the case it exists for.
/// python: def test_fallback_detection_still_catches_the_torch_models_without_torch()
pub fn r_test_fallback_detection_still_catches_the_torch_models_without_torch() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_fallback_detection_still_catches_the_torch_models_without_torch") }

/// python: def test_series_taking_models_are_not_registered_as_cache_models()
pub fn r_test_series_taking_models_are_not_registered_as_cache_models() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_series_taking_models_are_not_registered_as_cache_models") }

/// python: def test_model_inputs_returns_an_array_for_series_models()
pub fn r_test_model_inputs_returns_an_array_for_series_models() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_model_inputs_returns_an_array_for_series_models") }

/// The fallback must not fail on the input shape a caller actually passes.
/// python: def test_linear_fallback_accepts_a_pandas_series()
pub fn r_test_linear_fallback_accepts_a_pandas_series() -> pyo3::PyResult<()> { todo!("port tests/test_model_probe.py::test_linear_fallback_accepts_a_pandas_series") }

