//! MIRROR of `scripts/handler_triage.py`.
//! Dump every silent-handler site with enough context to classify it.
//! 
//! Why this exists
//! ---------------
//! The sweep kept mis-classifying sites because a 6-line excerpt hides whether the
//! handler is (a) a real data drop, (b) control flow that the caller already
//! handles, or (c) an optional-dependency guard. Reading the *AST body* plus the
//! enclosing scope and the `try` that owns the handler makes the call decidable
//! without guessing.
//! 
//! Usage:  python scripts/handler_triage.py FILE [FILE ...]
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def dump(path)
pub fn r_dump() -> pyo3::PyResult<()> { todo!("port scripts/handler_triage.py::dump") }

/// python: def main()
pub fn r_main() -> pyo3::PyResult<()> { todo!("port scripts/handler_triage.py::main") }

