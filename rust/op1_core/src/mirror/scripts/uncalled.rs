//! MIRROR of `scripts/uncalled.py`.
//! SUPERSEDED by `vulture` -- kept only as a record (ledger R113).
//! 
//! Do not add new checks here. Measured two-way against vulture 2.16 on this tree:
//! 
//!     unused functions : vulture 144 | this 139 | in BOTH 138
//!     only vulture     : 6  -- all dynamic dispatch (`fit_lstm` etc. reached through
//!                              model_probe's `_import("operator1.models.forecasting", "fit_lstm")`),
//!                              handled by vulture's --ignore-names in scripts/gate.sh
//!     only this        : 1  -- a SCOPE difference, not a detection one: vulture had simply
//!                              not been passed consolidate_app.py
//! 
//! and vulture additionally reports categories a module-level walker structurally cannot
//! see: 275 unused variables, 218 unused attributes, 43 unused methods, 10 unused classes,
//! 5 unused properties, 1 unsatisfiable condition, 1 unreachable block.
//! 
//! So `scripts/gate.sh` now runs vulture (step 5/6) and no longer runs this file. Keeping
//! both for the function category would be two implementations of one job -- the exact
//! duplication R103/R105/R110 are about.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def main()
pub fn r_main() -> pyo3::PyResult<()> { todo!("port scripts/uncalled.py::main") }

