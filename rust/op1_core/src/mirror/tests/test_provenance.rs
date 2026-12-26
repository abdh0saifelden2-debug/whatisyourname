//! MIRROR of `tests/test_provenance.py`.
//! Tests for run provenance capture.
//! 
//! The two properties that matter most, and why:
//! 
//! 1. **A secret on the command line must not be written.** ``--api-key xyz`` is a
//!    normal way to run this pipeline, and the provenance file is a plaintext
//!    artifact. A leak there is permanent.
//! 2. **Capture must never raise.** It runs at startup; a missing ``git`` binary or
//!    an unreadable directory must degrade to a recorded error, not a dead run.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The token after a secret-looking flag must not survive.
/// python: def test_flag_value_is_redacted()
pub fn r_test_flag_value_is_redacted() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_flag_value_is_redacted") }

/// ``--token=abc`` carries the value inline and must be rewritten.
/// python: def test_inline_flag_value_is_redacted()
pub fn r_test_inline_flag_value_is_redacted() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_inline_flag_value_is_redacted") }

/// python: def test_each_secret_flag_family_is_covered(flag)
pub fn r_test_each_secret_flag_family_is_covered() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_each_secret_flag_family_is_covered") }

/// A 32+ char mixed credential literal with no flag is treated as a credential.
/// python: def test_bare_credential_looking_token_is_redacted()
pub fn r_test_bare_credential_looking_token_is_redacted() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_bare_credential_looking_token_is_redacted") }

/// Redaction must not swallow paths, which are long and common.
/// python: def test_ordinary_paths_and_urls_are_not_redacted()
pub fn r_test_ordinary_paths_and_urls_are_not_redacted() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_ordinary_paths_and_urls_are_not_redacted") }

/// An API key in the environment must not reach the written file.
/// python: def test_env_allowlist_does_not_leak_secrets(monkeypatch, tmp_path)
pub fn r_test_env_allowlist_does_not_leak_secrets() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_env_allowlist_does_not_leak_secrets") }

/// python: def test_unknown_env_key_is_not_recorded(monkeypatch, tmp_path)
pub fn r_test_unknown_env_key_is_not_recorded() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_unknown_env_key_is_not_recorded") }

/// python: def test_record_has_required_fields(tmp_path)
pub fn r_test_record_has_required_fields() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_record_has_required_fields") }

/// Two captures produce two independently parseable lines.
/// python: def test_append_is_jsonl(tmp_path)
pub fn r_test_append_is_jsonl() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_append_is_jsonl") }

/// python: def test_read_records_skips_a_truncated_tail(tmp_path)
pub fn r_test_read_records_skips_a_truncated_tail() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_read_records_skips_a_truncated_tail") }

/// The diff body must never be written; only a fingerprint.
/// python: def test_diff_is_hashed_not_stored(tmp_path)
pub fn r_test_diff_is_hashed_not_stored() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_diff_is_hashed_not_stored") }

/// python: def test_capture_never_raises_when_git_is_missing(monkeypatch, tmp_path)
pub fn r_test_capture_never_raises_when_git_is_missing() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_capture_never_raises_when_git_is_missing") }

/// python: def test_capture_never_raises_when_git_times_out(monkeypatch, tmp_path)
pub fn r_test_capture_never_raises_when_git_times_out() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_capture_never_raises_when_git_times_out") }

/// An unwritable path is reported in the record, not raised.
/// python: def test_capture_records_write_failure_without_raising(monkeypatch, tmp_path)
pub fn r_test_capture_records_write_failure_without_raising() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_capture_records_write_failure_without_raising") }

/// A very dirty tree must not produce an unbounded record.
/// python: def test_git_status_is_truncated(monkeypatch, tmp_path)
pub fn r_test_git_status_is_truncated() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_git_status_is_truncated") }

/// python: def test_extra_fields_are_kept_and_unserialisable_ones_stringified(tmp_path)
pub fn r_test_extra_fields_are_kept_and_unserialisable_ones_stringified() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_extra_fields_are_kept_and_unserialisable_ones_stringified") }

/// python: def test_render_is_human_readable(tmp_path)
pub fn r_test_render_is_human_readable() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_render_is_human_readable") }

/// python: def test_render_handles_no_records()
pub fn r_test_render_handles_no_records() -> pyo3::PyResult<()> { todo!("port tests/test_provenance.py::test_render_handles_no_records") }

