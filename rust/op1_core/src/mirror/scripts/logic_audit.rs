//! MIRROR of `scripts/logic_audit.py`.
//! Defect classes that a handler-scan cannot see, over every function in the repo.
//! 
//! WHY THIS IS SEPARATE FROM scripts/fn_inventory.py
//! -------------------------------------------------
//! `skill_review.py` finds silent handlers, dropped values, skips, secrets. Every real
//! defect this engagement found by HAND was invisible to it:
//! 
//!   R79/R80  a method COMPUTED but never consumed   -> needs a call-graph read
//!   R81      a formula omitted a term its comment named -> needs comment-vs-code compare
//!   R82/R83  a function that could never execute (wrong API, unreachable input) -> needs execution
//!   R76      a plan claiming a feature the code lacks -> needs claim-vs-code compare
//! 
//! This script approximates the three that can be found mechanically:
//! 
//!   A. docstring/comment CONTRADICTION -- a function whose own docstring or inline
//!      comment promises a term, an argument, or a step the body does not contain.
//!   B. dead function -- defined once, never referenced anywhere else in the repo.
//!   C. constant-return / stub body -- a function whose body is exactly `return None`
//!      or `pass` with a docstring claiming real work.
//! 
//! Nothing here is a finding. It is a ranked reading order with the evidence attached.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def files()
pub fn r_files() -> pyo3::PyResult<()> { todo!("port scripts/logic_audit.py::files") }

/// python: def main()
pub fn r_main() -> pyo3::PyResult<()> { todo!("port scripts/logic_audit.py::main") }

