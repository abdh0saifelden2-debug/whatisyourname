//! MIRROR of `scripts/skill_review.py`.
//! Skill-driven review pass that runs ALONGSIDE ruff, not instead of it.
//! 
//! Why this exists
//! ---------------
//! `ruff` is an AST linter: it sees syntax, unused names, and formatting. It cannot see the defect
//! classes this engagement actually kept shipping:
//! 
//! * **Silent swallowing** (`except Exception: pass`) — ruff's S110 catches the literal `pass`, but
//!   not `except Exception: return None`, `except Exception: continue`, or a bare
//!   `except Exception: logger.debug(...)` on a path where silence is indistinguishable from success.
//! * **Write-only / computed-then-dropped values** — a field or local that is assigned and never
//!   consulted. This is the F08 class, and no linter flags it.
//! * **A test that cannot fail** — an assertion whose pre-fix state also satisfies it. This session
//!   produced two of those (R42, and R55's forerunner), and ruff is blind to them by construction.
//! * **A handler that returns a wrong-but-plausible value** — the `-1`/`0`/`""` that reads as data.
//! 
//! The rule this file implements (user-stated): **every time ruff runs, these checks run too.** So the
//! invocation is one command, and the report separates what ruff proved from what this proved.
//! 
//! Usage:
//!     python scripts/skill_review.py            # review the whole repo
//!     python scripts/skill_review.py PATH ...   # review specific files/dirs
//! 
//! Exit codes: 0 clean, 1 findings present, 2 usage/IO error.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// One review finding, with the citation the code-review skill requires.
pub struct Finding {
    // TODO: fields from the Python implementation
}

impl Finding {
    /// python: def __str__(self)
    pub fn r___str__(&self) -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::Finding.__str__") }
}

/// python: def _py_files(targets)
pub fn r__py_files() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::_py_files") }

/// True when the handler's own body text states WHY the exception is ignored.
/// python: def _rationale_present(source_lines, handler)
pub fn r__rationale_present() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::_rationale_present") }

/// Flag handlers whose whole body is `pass`/`continue`/`break`, or a bare `return`.
/// python: def check_silent_handlers(tree, path, src)
pub fn r_check_silent_handlers() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::check_silent_handlers") }

/// python: def _is_docstring(stmt)
pub fn r__is_docstring() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::_is_docstring") }

/// python: def _uses(node, name)
pub fn r__uses() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::_uses") }

/// Flag function-local names that are assigned but never loaded.
/// python: def check_unused_locals(tree, path)
pub fn r_check_unused_locals() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::check_unused_locals") }

/// Flag `pytest.skip(...)` whose message does not name an environment limit.
/// python: def check_skips(tree, path)
pub fn r_check_skips() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::check_skips") }

/// Flag a literal assigned to a secret-named variable (20+ alnum chars).
/// python: def check_hardcoded_secrets(tree, path)
pub fn r_check_hardcoded_secrets() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::check_hardcoded_secrets") }

/// python: def review(targets)
pub fn r_review() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::review") }

/// python: def main(argv)
pub fn r_main() -> pyo3::PyResult<()> { todo!("port scripts/skill_review.py::main") }

