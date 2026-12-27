//! MIRROR of `operator1/stages/__init__.py`.
//! Staged pipeline sub-stage functions.
//! 
//! Each module contains per-model sub-stage functions that read from and
//! write to a PipelineState object.  Between sub-stages the state is
//! serialized to disk so execution can resume in a fresh process.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

// no functions or classes in operator1/stages/__init__.py (data / re-export module)
