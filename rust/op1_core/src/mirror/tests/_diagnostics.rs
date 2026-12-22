//! MIRROR of `tests/_diagnostics.py`.
//! Diagnostics for the mistakes this project actually made — no skip gatekeeping.
//! 
//! ## What this is, and what it deliberately is NOT
//! 
//! The operator's challenge was: *"research Qlib for what they have in that regard as I don't
//! trust you to build anything without an expert reference."* The answer changed the design.
//! 
//! **Qlib does not regulate skips at all.** Read at source (`microsoft/qlib@main`):
//! `tests/conftest.py` (85 lines) and `tests/pytest.ini` (8 lines) contain no skip hook, no
//! justification registry and no audit flag; `test_qlib_from_source.yml` and
//! `test_qlib_from_source_slow.yml` run plain `pytest . -m "not slow"` and `pytest . -m "slow"`.
//! Qlib solves the problem **structurally** instead:
//! 
//! * real fixtures built into `tmp_path` (`workflow_context` writes a synthetic market), so tests
//!   do not skip for want of data;
//! * `collect_ignore` for platform impossibilities (`tests/conftest.py:7-16`), so an unrunnable
//!   test is **never collected** rather than collected-and-skipped;
//! * CI running the suite **twice by marker**, so anything excluded from one pass is included in
//!   the other.
//! 
//! So the skip-audit registry I first wrote was an invention, and a strictly weaker idea than
//! Qlib's: a registry **permits** a hole where Qlib's structure closes it. That code is deleted.
//! `tests/pytest.ini` now ports the marker declarations, and CI runs both marker passes.
//! 
//! ## What remains here: diagnostics for observed, real mistakes
//! 
//! These helpers exist because of bugs that actually happened in this repo, and they are the
//! "debugger" that reports what went wrong instead of leaving a bare exception:
//! 
//! * ``getattr(obj, "start_index", -999)`` returned the default for **every** object because the
//!   real field is ``start_idx`` — so a test failed with "planted duplicate at 120 not among
//!   [-999, -999, ...]", which reads as a DTW defect and was a typo. → :func:`require_attr`
//! * ``float(res.copula_correlation)`` — the field is a **nested dict** (a correlation matrix).
//!   → :func:`describe`
//! * ``bar.open`` over what is actually a single ``OHLCCandle``, not a list. → :func:`describe`
//! * ``run_genetic_optimization(n_features=..., objective=...)`` when the real signature is
//!   ``(cache, forecast_result, population_size=...)``. → :func:`call_with_hint`, plus
//!   :func:`call_try_kwargs`
//! 
//! ``call_try_kwargs`` is the one piece ported *directly* from Qlib: `utils/mod.py:237-243`
//! calls ``klass(**cls_kwargs, **try_kwargs, **kwargs)`` and, on ``TypeError``, retries with only
//! ``cls_kwargs``/``kwargs`` — a principled degrade that drops the optional arguments rather than
//! masking the failure with a default.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A one-block, human-readable description of what ``obj`` actually is.
/// python: def describe(obj, name)
pub fn r_describe() -> pyo3::PyResult<()> { todo!("port tests/_diagnostics.py::describe") }

/// The real signature, plus the module and file it came from.
/// python: def describe_callable(fn)
pub fn r_describe_callable() -> pyo3::PyResult<()> { todo!("port tests/_diagnostics.py::describe_callable") }

/// Get ``obj.name`` or raise with the object's REAL field list.
/// python: def require_attr(obj, name)
pub fn r_require_attr() -> pyo3::PyResult<()> { todo!("port tests/_diagnostics.py::require_attr") }

/// Assert a dataclass/object carries every named field, naming what it does have.
/// python: def require_fields(obj, *names)
pub fn r_require_fields() -> pyo3::PyResult<()> { todo!("port tests/_diagnostics.py::require_fields") }

/// Call ``fn``; on TypeError, re-raise with the real signature attached.
/// python: def call_with_hint(fn, *args, **kwargs)
pub fn r_call_with_hint() -> pyo3::PyResult<()> { todo!("port tests/_diagnostics.py::call_with_hint") }

/// Call ``fn`` passing optional ``decorate`` kwargs, degrading on TypeError.
/// python: def call_try_kwargs(fn, args, kwargs, **decorate)
pub fn r_call_try_kwargs() -> pyo3::PyResult<()> { todo!("port tests/_diagnostics.py::call_try_kwargs") }

