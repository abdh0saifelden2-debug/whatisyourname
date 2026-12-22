//! MIRROR of `scripts/rust_mirror.py`.
//! Generate a Rust mirror tree: one Rust file per Python file (plan B).
//! 
//! The user's direction is file-for-file: every Python file in this repository
//! gets a Rust counterpart. This script produces the *scaffold* for that mirror
//! and tracks which files have been actually converted versus which are still
//! stubs.
//! 
//! It does NOT pretend to translate. What it does:
//! 
//! * mirrors the directory layout under ``rust/op1_core/src/``
//! * emits one ``.rs`` file per ``.py`` file
//! * extracts the module docstring as ``//!`` (Rust module docs)
//! * extracts classes as ``pub struct`` and functions as ``pub fn`` stubs whose
//!   bodies are ``todo!("...")``
//! * records the original Python signature in a comment
//! * writes ``mod.rs`` files so the tree compiles as a module graph
//! * writes ``rust/MIRROR_MANIFEST.json`` mapping python -> rust plus a status
//!   (``converted`` / ``stub``)
//! 
//! Re-run this after editing a Python file; it will not overwrite a file whose
//! status is ``converted`` (hand-converted bodies must not be lost).
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def python_files()
pub fn r_python_files() -> pyo3::PyResult<()> { todo!("port scripts/rust_mirror.py::python_files") }

/// python: def rust_path_for(py)
pub fn r_rust_path_for() -> pyo3::PyResult<()> { todo!("port scripts/rust_mirror.py::rust_path_for") }

/// python: def _docstring(node)
pub fn r__docstring() -> pyo3::PyResult<()> { todo!("port scripts/rust_mirror.py::_docstring") }

/// python: def _py_signature(node)
pub fn r__py_signature() -> pyo3::PyResult<()> { todo!("port scripts/rust_mirror.py::_py_signature") }

/// Best-effort literal for a module constant, as a comment.
/// python: def _constant_value(node)
pub fn r__constant_value() -> pyo3::PyResult<()> { todo!("port scripts/rust_mirror.py::_constant_value") }

/// Return (rust_source, info) for one python file.
/// python: def scaffold_file(py_rel)
pub fn r_scaffold_file() -> pyo3::PyResult<()> { todo!("port scripts/rust_mirror.py::scaffold_file") }

/// python: def main()
pub fn r_main() -> pyo3::PyResult<()> { todo!("port scripts/rust_mirror.py::main") }

