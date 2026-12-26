//! MIRROR of `tests/test_safe_pickle.py`.
//! Tests for restricted unpickling.
//! 
//! The load-bearing test is :func:`test_real_pipeline_state_round_trips`: a
//! restricted loader that cannot read our own checkpoints would break resume, and
//! that failure would only surface at resume time -- the worst possible moment.
//! Every other test here is about refusing the wrong thing.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A global whose module is not on the allowlist.
pub struct _Dangerous {
    // TODO: fields from the Python implementation
}

impl _Dangerous {
    /// python: def __reduce__(self)
    pub fn r___reduce__(&self) -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::_Dangerous.__reduce__") }
}

/// python: def _write(obj, tmp_path)
pub fn r__write() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::_write") }

/// A real checkpoint must load through the restricted loader, unchanged.
/// python: def test_real_pipeline_state_round_trips(tmp_path, monkeypatch)
pub fn r_test_real_pipeline_state_round_trips() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_real_pipeline_state_round_trips") }

/// Our own result dataclasses must pass the allowlist.
/// python: def test_project_dataclass_round_trips(tmp_path)
pub fn r_test_project_dataclass_round_trips() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_project_dataclass_round_trips") }

/// A pickle naming an off-allowlist callable must raise, by name.
/// python: def test_disallowed_global_is_refused(tmp_path)
pub fn r_test_disallowed_global_is_refused() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_disallowed_global_is_refused") }

/// Qlib's rule: never fall back to the unrestricted loader on failure.
/// python: def test_refusal_does_not_silently_retry_unsafely(tmp_path, monkeypatch)
pub fn r_test_refusal_does_not_silently_retry_unsafely() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_refusal_does_not_silently_retry_unsafely") }

/// python: def test_allowlist_accepts_known_prefixes()
pub fn r_test_allowlist_accepts_known_prefixes() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_allowlist_accepts_known_prefixes") }

/// python: def test_allowlist_rejects_unknown_prefixes()
pub fn r_test_allowlist_rejects_unknown_prefixes() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_allowlist_rejects_unknown_prefixes") }

/// python: def test_env_escape_hatch_loads_with_a_warning(tmp_path, monkeypatch)
pub fn r_test_env_escape_hatch_loads_with_a_warning() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_env_escape_hatch_loads_with_a_warning") }

/// python: def test_load_trusted_warns_every_time(tmp_path)
pub fn r_test_load_trusted_warns_every_time() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_load_trusted_warns_every_time") }

/// python: def test_file_object_is_accepted(tmp_path)
pub fn r_test_file_object_is_accepted() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_file_object_is_accepted") }

/// A plain dict round-trips; the loader is not stricter than it needs to be.
/// python: def test_default_path_writing_still_works(tmp_path)
pub fn r_test_default_path_writing_still_works() -> pyo3::PyResult<()> { todo!("port tests/test_safe_pickle.py::test_default_path_writing_still_works") }

