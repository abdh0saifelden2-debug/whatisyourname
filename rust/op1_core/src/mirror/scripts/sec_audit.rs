//! MIRROR of `scripts/sec_audit.py`.
//! Security-focused AST sweep over every Python file.
//! 
//! WHY THIS IS A SEPARATE PASS FROM THE CORRECTNESS SCAN
//! -----------------------------------------------------
//! `skill_review.py` finds silent handlers and dead values. `fn_inventory`/`uncalled`
//! find unreachable code. None of them ask: does this code hand untrusted input to
//! an interpreter, a shell, a deserialiser, or a filesystem path?
//! 
//! Every check below is a SINK, not a verdict. A sink with a literal argument is
//! fine; a sink fed by runtime data is a hypothesis that needs a source traced to it.
//! The output is therefore (sink, line, argument-shape) -- never "vulnerable".
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def dotted(node)
pub fn r_dotted() -> pyo3::PyResult<()> { todo!("port scripts/sec_audit.py::dotted") }

/// python: def scan(path)
pub fn r_scan() -> pyo3::PyResult<()> { todo!("port scripts/sec_audit.py::scan") }

/// python: def main()
pub fn r_main() -> pyo3::PyResult<()> { todo!("port scripts/sec_audit.py::main") }

