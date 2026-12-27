//! MIRROR of `tests/test_model_config_wiring.py`.
//! `ModelConfig` publishes nine regime-selected values; ONE of them reaches a model (R155).
//! 
//! Measured 2026-12-20 with an AST attribute scan over `operator1/`, `main.py`,
//! `dashboard.py`, `backtest_runner.py`, `run.py`: of the nine `ModelConfig` fields only
//! `mc_n_paths` has a consumer (`stage7_integration.py:67` ->
//! `run_scenario_engine(n_paths=...)`). The other eight are set per regime in
//! `_MODEL_CONFIGS`, interpolated by `get_soft_transition_config`, serialised into the
//! company profile, and read by nothing.
//! 
//! The defect was in the REPORT: `_build_unified_survival_system_section` rendered them as
//! 
//!     **Model Reconfiguration:**
//!     - Kalman noise: 5.0x process, 3.0x observation
//!     - NN lookback capped at 5 days
//!     - MC simulation: 30,000 paths, P99 stress
//! 
//! which tells an operator the pipeline reconfigured the Kalman filter and the neural
//! network. It did not: `fit_kalman` takes no noise argument at all, the particle filter's
//! `process_noise`/`observation_noise` are never overridden, and no stress percentile exists
//! in the Monte Carlo (`monte_carlo.py` computes p5/p95 only).
//! 
//! The fix: a measured `MODEL_CONFIG_CONSUMERS` table in the controller, a derived
//! `model_config_applied` block in the profile, and a report that separates what is in force
//! from what is only recorded. These tests pin all three, and fail on the reverted code.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _field_names()
pub fn r__field_names() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::_field_names") }

/// Map attribute name -> every `.<attr>` access site outside the controller.
/// python: def _attribute_index()
pub fn r__attribute_index() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::_attribute_index") }

/// Every `.<field>` attribute access outside the controller that DEFINES it.
/// python: def _consumer_hits(field)
pub fn r__consumer_hits() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::_consumer_hits") }

/// The four false claims must be gone from the rendered section.
/// python: def test_the_report_no_longer_claims_a_reconfiguration_that_did_not_happen()
pub fn r_test_the_report_no_longer_claims_a_reconfiguration_that_did_not_happen() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_the_report_no_longer_claims_a_reconfiguration_that_did_not_happen") }

/// The reader must be told the difference, in words.
/// python: def test_the_report_names_the_unwired_values_as_recorded_not_applied()
pub fn r_test_the_report_names_the_unwired_values_as_recorded_not_applied() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_the_report_names_the_unwired_values_as_recorded_not_applied") }

/// The fix must not have silenced the one value that IS in force.
/// python: def test_the_only_wired_field_is_still_reported_as_a_real_value()
pub fn r_test_the_only_wired_field_is_still_reported_as_a_real_value() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_the_only_wired_field_is_still_reported_as_a_real_value") }

/// A field added to MODEL_CONFIG_CONSUMERS must have an attribute access somewhere.
/// python: def test_every_declared_consumer_is_a_real_one()
pub fn r_test_every_declared_consumer_is_a_real_one() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_every_declared_consumer_is_a_real_one") }

/// The OTHER direction of the declare-then-verify contract.
/// python: def test_every_wired_field_is_declared_as_wired()
pub fn r_test_every_wired_field_is_declared_as_wired() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_every_wired_field_is_declared_as_wired") }

/// Pin the measured count so a new field cannot silently join the wired side.
/// python: def test_the_unwired_set_is_exactly_what_was_measured()
pub fn r_test_the_unwired_set_is_exactly_what_was_measured() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_the_unwired_set_is_exactly_what_was_measured") }

/// `to_profile_dict` must expose the applied/unwired split the report reads.
/// python: def test_the_profile_carries_the_derived_applied_block()
pub fn r_test_the_profile_carries_the_derived_applied_block() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_the_profile_carries_the_derived_applied_block") }

/// Two of the eight have names that read as if they were wired; record the truth.
/// python: def test_the_monte_carlo_fields_are_unwired_and_stay_that_way(field)
pub fn r_test_the_monte_carlo_fields_are_unwired_and_stay_that_way() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_the_monte_carlo_fields_are_unwired_and_stay_that_way") }

/// R156 measured six accessors with ZERO references. Pin it, don't hide it.
/// python: def test_the_six_declared_accessors_are_still_unreferenced()
pub fn r_test_the_six_declared_accessors_are_still_unreferenced() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_the_six_declared_accessors_are_still_unreferenced") }

/// The aggregator uses the FIXED horizon table, not the regime's subset.
/// python: def test_horizon_compression_is_reported_but_not_applied()
pub fn r_test_horizon_compression_is_reported_but_not_applied() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_horizon_compression_is_reported_but_not_applied") }

/// The two override builders have no caller outside the controller itself.
/// python: def test_correlation_switching_is_report_only()
pub fn r_test_correlation_switching_is_report_only() -> pyo3::PyResult<()> { todo!("port tests/test_model_config_wiring.py::test_correlation_switching_is_report_only") }

