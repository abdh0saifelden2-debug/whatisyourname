//! MIRROR of `tests/test_probe_registration.py`.
//! R91: every implemented probe strategy must be dispatched to the market it names.
//! 
//! Each probe's docstring names the market pattern it was written for. A probe that
//! exists but is registered in no market config is a blind spot inside a RUNNING
//! diagnostic: the market still reports a populated result, so the failure is silent.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _registered()
pub fn r__registered() -> pyo3::PyResult<()> { todo!("port tests/test_probe_registration.py::_registered") }

/// python: def _probe_defs()
pub fn r__probe_defs() -> pyo3::PyResult<()> { todo!("port tests/test_probe_registration.py::_probe_defs") }

/// A probe defined but never dispatched is dead diagnostic capability.
/// python: def test_every_probe_is_registered_somewhere()
pub fn r_test_every_probe_is_registered_somewhere() -> pyo3::PyResult<()> { todo!("port tests/test_probe_registration.py::test_every_probe_is_registered_somewhere") }

/// python: def test_each_named_probe_reaches_the_market_its_docstring_names()
pub fn r_test_each_named_probe_reaches_the_market_its_docstring_names() -> pyo3::PyResult<()> { todo!("port tests/test_probe_registration.py::test_each_named_probe_reaches_the_market_its_docstring_names") }

