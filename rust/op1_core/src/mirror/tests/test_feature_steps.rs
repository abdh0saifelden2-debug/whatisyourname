//! MIRROR of `tests/test_feature_steps.py`.
//! The step registry must match reality, and its flags must match behaviour.
//! 
//! Two independent guarantees, both cheap and both currently absent:
//! 
//! 1. **Completeness** — every ``compute_*`` defined in ``operator1/features/`` is
//!    accounted for, either as a runnable step or as an explicit
//!    ``NON_STEP_COMPUTATIONS`` entry. A new function that nobody registers fails
//!    here, which is the ``return_5d`` class of defect closed structurally: a name
//!    that exists but is not wired, with nothing to notice.
//! 
//! 2. **Honesty** — ``readonly`` is measured, not declared. The measurement says
//!    **7 of 14** frame-transformers mutate their input, which contradicts the
//!    natural assumption that a "compute" function returns a frame. These tests
//!    re-run the measurement so a function that starts or stops mutating cannot
//!    drift from its flag; a wrong ``True`` would make ``FnStep`` pass a copy and
//!    silently discard the work.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Every ``compute_*`` function actually defined in the features package.
/// python: def _defined_compute_names()
pub fn r__defined_compute_names() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::_defined_compute_names") }

/// Fixed, network-free substitutes for the steps that would otherwise fetch (F28).
/// python: def _injected_io()
pub fn r__injected_io() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::_injected_io") }

/// A cache-shaped frame wide enough for the sentinel-based steps to run.
/// python: def _fixture_frame(rows)
pub fn r__fixture_frame() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::_fixture_frame") }

/// No ``compute_*`` may exist without being registered or explicitly excluded.
/// python: def test_every_compute_function_is_accounted_for()
pub fn r_test_every_compute_function_is_accounted_for() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_every_compute_function_is_accounted_for") }

/// A registered name with no function behind it would fail at call time.
/// python: def test_registry_declares_nothing_that_does_not_exist()
pub fn r_test_registry_declares_nothing_that_does_not_exist() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_registry_declares_nothing_that_does_not_exist") }

/// python: def test_registry_covers_every_definition_exactly_once()
pub fn r_test_registry_covers_every_definition_exactly_once() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_registry_covers_every_definition_exactly_once") }

/// The exclusion list must be accurate, or it hides a step.
/// python: def test_non_step_computations_are_really_not_frame_transformers()
pub fn r_test_non_step_computations_are_really_not_frame_transformers() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_non_step_computations_are_really_not_frame_transformers") }

/// Run *fn* on a throwaway frame and report whether the input changed.
/// python: def _mutates(fn)
pub fn r__mutates() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::_mutates") }

/// A wrong ``readonly=True`` makes the adapter discard the step's work.
/// python: def test_declared_readonly_functions_do_not_mutate(name)
pub fn r_test_declared_readonly_functions_do_not_mutate() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_declared_readonly_functions_do_not_mutate") }

/// The inverse: a mutating step must not be described as read-only.
/// python: def test_declared_mutating_functions_are_not_marked_readonly(name)
pub fn r_test_declared_mutating_functions_are_not_marked_readonly() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_declared_mutating_functions_are_not_marked_readonly") }

/// Guards the measurement itself: if everything became read-only, the
/// python: def test_at_least_one_step_mutates()
pub fn r_test_at_least_one_step_mutates() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_at_least_one_step_mutates") }

/// python: def test_build_steps_returns_fn_steps_satisfying_the_protocol()
pub fn r_test_build_steps_returns_fn_steps_satisfying_the_protocol() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_build_steps_returns_fn_steps_satisfying_the_protocol") }

/// python: def test_readonly_steps_run_and_return_a_frame()
pub fn r_test_readonly_steps_run_and_return_a_frame() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_readonly_steps_run_and_return_a_frame") }

/// ``options_signals`` needs a ticker; the override path must reach it.
/// python: def test_overrides_supply_required_inputs()
pub fn r_test_overrides_supply_required_inputs() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_overrides_supply_required_inputs") }

/// python: def test_unknown_override_is_loud()
pub fn r_test_unknown_override_is_loud() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_unknown_override_is_loud") }

/// Two read-only steps in order: the frame grows and nothing is lost.
/// python: def test_steps_can_be_chained_through_run_steps()
pub fn r_test_steps_can_be_chained_through_run_steps() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_steps_can_be_chained_through_run_steps") }

/// A rename must not leave a stale name in the order.
/// python: def test_pipeline_order_names_only_registered_steps()
pub fn r_test_pipeline_order_names_only_registered_steps() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_pipeline_order_names_only_registered_steps") }

/// python: def test_pipeline_order_has_no_duplicates()
pub fn r_test_pipeline_order_has_no_duplicates() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_pipeline_order_has_no_duplicates") }

/// Order is semantic: derived_variables adds the columns others read.
/// python: def test_derived_variables_precedes_its_consumers()
pub fn r_test_derived_variables_precedes_its_consumers() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_derived_variables_precedes_its_consumers") }

/// It produces ``_zscore_`` columns from the others, so nothing may follow it.
/// python: def test_feature_normalization_is_last()
pub fn r_test_feature_normalization_is_last() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_feature_normalization_is_last") }

/// python: def test_ordered_steps_returns_the_order_and_is_runnable()
pub fn r_test_ordered_steps_returns_the_order_and_is_runnable() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_ordered_steps_returns_the_order_and_is_runnable") }

/// python: def test_ordered_steps_forwards_overrides()
pub fn r_test_ordered_steps_forwards_overrides() -> pyo3::PyResult<()> { todo!("port tests/test_feature_steps.py::test_ordered_steps_forwards_overrides") }

