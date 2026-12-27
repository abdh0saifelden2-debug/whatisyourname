//! MIRROR of `scripts/handler_triage_apply.py`.
//! Apply silent-handler triage decisions to a file, bottom-up.
//! 
//! Sites are (lineno, mode, payload):
//!   'intentional' -> keep `pass`/`continue` but state WHY, in the handler body
//!   'log'         -> emit logger.debug(payload) before the fallthrough
//! 
//! Two rules learned the hard way in this sweep:
//!   1. Descending order is MANDATORY. A replacement that changes the line count
//!      shifts every later site's index; running top-down corrupted two edits.
//!   2. A comment appended to the `except` line can exceed the 100-char limit and
//!      force ruff to reformat the handler into a multi-line `except (`. Notes
//!      therefore ALWAYS go in the body, wrapped to fit, and the marker token
//!      `INTENTIONAL` lives on a body line (scripts/skill_review.py scans the
//!      handler's full line range for it).
//! 
//! 3. THIS MODULE ONLY EDITS HANDLERS. It must never rename identifiers. A helper
//!    that "fixed unused locals" lived here briefly and, run over an untracked test,
//!    renamed a fake's class attribute from Ticker to _Ticker. The resolver then hit
//!    AttributeError inside a `try` that logs at DEBUG, silently fell back to a proxy,
//!    and 12 tests failed with symptom values pointing at the wrong cause. Renaming is
//!    only safe for a name provably local to a function: an attribute of an injected
//!    fake, a dataclass field, and a ClassVar are indistinguishable to an AST visitor
//!    and all break a contract. Ledger R74.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def apply(path, sites, limit)
pub fn r_apply() -> pyo3::PyResult<()> { todo!("port scripts/handler_triage_apply.py::apply") }

