//! MIRROR of `tests/test_registry.py`.
//! Tests for the component registry.
//! 
//! The registry only earns its place if it is the *single* source of truth. The
//! tests here are mostly about that: that a duplicate registration is refused
//! (rather than silently overwriting, which is how two declarations drift apart),
//! that lookup gives a useful error, and that the legacy module-level names are
//! *dictionaries derived from the registry* rather than an independent copy.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _component(name, **kw)
pub fn r__component() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::_component") }

/// python: def test_register_and_get_round_trip()
pub fn r_test_register_and_get_round_trip() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_register_and_get_round_trip") }

/// A silent overwrite is how two declarations of one model drift apart.
/// python: def test_duplicate_registration_is_refused()
pub fn r_test_duplicate_registration_is_refused() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_duplicate_registration_is_refused") }

/// python: def test_unknown_name_error_suggests_close_matches()
pub fn r_test_unknown_name_error_suggests_close_matches() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_unknown_name_error_suggests_close_matches") }

/// python: def test_unknown_name_with_no_resemblance_has_no_suggestion()
pub fn r_test_unknown_name_with_no_resemblance_has_no_suggestion() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_unknown_name_with_no_resemblance_has_no_suggestion") }

/// python: def test_names_are_sorted_and_filterable()
pub fn r_test_names_are_sorted_and_filterable() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_names_are_sorted_and_filterable") }

/// python: def test_components_are_sorted_by_name()
pub fn r_test_components_are_sorted_by_name() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_components_are_sorted_by_name") }

/// python: def test_iteration_yields_components()
pub fn r_test_iteration_yields_components() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_iteration_yields_components") }

/// python: def test_contains_rejects_non_strings()
pub fn r_test_contains_rejects_non_strings() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_contains_rejects_non_strings") }

/// python: def test_component_defaults_are_conservative()
pub fn r_test_component_defaults_are_conservative() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_component_defaults_are_conservative") }

/// Immutable so a registration cannot be mutated behind the registry's back.
/// python: def test_component_is_frozen()
pub fn r_test_component_is_frozen() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_component_is_frozen") }

/// python: def test_call_adapter_receives_data_and_kwargs()
pub fn r_test_call_adapter_receives_data_and_kwargs() -> pyo3::PyResult<()> { todo!("port tests/test_registry.py::test_call_adapter_receives_data_and_kwargs") }

