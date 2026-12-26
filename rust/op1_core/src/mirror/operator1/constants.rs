//! MIRROR of `operator1/constants.py`.
//! Global constants for Operator 1 pipeline.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Return (start, end) date window computed at call time.
/// python: def get_date_window(years)
pub fn r_get_date_window() -> pyo3::PyResult<()> { todo!("port operator1/constants.py::get_date_window") }

