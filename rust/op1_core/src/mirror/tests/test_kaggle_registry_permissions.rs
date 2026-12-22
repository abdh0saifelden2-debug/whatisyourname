//! MIRROR of `tests/test_kaggle_registry_permissions.py`.
//! The registry's owner-only rule existed but nothing ran it, and two readers are unused (R163).
//! 
//! `operator1/monitoring/kaggle_registry.py` is the append-only record of every kernel
//! this project pushed. Measured 2026-12-20:
//! 
//! * **The permission rule never ran.** `ensure_dir()` created the registry directory
//!   `0o700` (owner-only), and it had **0 callers** — every real write went through
//!   `record()`, whose plain `mkdir(parents=True, exist_ok=True)` used the default
//!   umask. Measured side by side on this machine: `record()` -> **0o775**,
//!   `ensure_dir()` -> **0o700**, and the real `~/.kaggle/kernel-registry` is
//!   **drwxrwxr-x (775)**. The contents are kernel refs only (no secrets), so this is a
//!   hardening gap rather than a credential exposure — but the rule was dead code that
//!   read as protection.
//! * **`show`** — 0 callers. A debug/CLI convenience over `read_events` (11 reads).
//! * **`last_push_version`** — 0 callers. `record_push` stores `version` and nothing
//!   reads it back; a re-push guard would be the natural consumer, which is a push
//!   behaviour change (rules 6-8), so the reader is recorded rather than wired.
//! 
//! Fixed by making the rule a shared `_ensure_parent(directory)` that `record()` calls
//! and `ensure_dir()` delegates to — one implementation, and it now actually runs. The
//! `path=` override is also corrected: the old form always touched `REGISTRY_DIR`
//! regardless of the path the caller asked for.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The rule must run on the real write path, not only behind `ensure_dir()`.
/// python: def test_record_creates_an_owner_only_directory(tmp_path)
pub fn r_test_record_creates_an_owner_only_directory() -> pyo3::PyResult<()> { todo!("port tests/test_kaggle_registry_permissions.py::test_record_creates_an_owner_only_directory") }

/// Two copies of the permission rule is the clause-14 drift vector.
/// python: def test_ensure_dir_and_record_share_one_implementation()
pub fn r_test_ensure_dir_and_record_share_one_implementation() -> pyo3::PyResult<()> { todo!("port tests/test_kaggle_registry_permissions.py::test_ensure_dir_and_record_share_one_implementation") }

/// `record(path=...)` must write where it is told, not to ~/.kaggle.
/// python: def test_the_path_override_does_not_touch_the_global_dir(tmp_path, monkeypatch)
pub fn r_test_the_path_override_does_not_touch_the_global_dir() -> pyo3::PyResult<()> { todo!("port tests/test_kaggle_registry_permissions.py::test_the_path_override_does_not_touch_the_global_dir") }

/// Real call sites for `name`, outside its own module.
/// python: def _call_sites(name)
pub fn r__call_sites() -> pyo3::PyResult<()> { todo!("port tests/test_kaggle_registry_permissions.py::_call_sites") }

/// RECORDED, not fixed: accurate but unreferenced.
/// python: def test_the_two_unused_readers_are_still_unused(name)
pub fn r_test_the_two_unused_readers_are_still_unused() -> pyo3::PyResult<()> { todo!("port tests/test_kaggle_registry_permissions.py::test_the_two_unused_readers_are_still_unused") }

/// The guard must be selective: these three ARE used, so asserting they are unused
/// python: def test_the_live_readers_are_still_live()
pub fn r_test_the_live_readers_are_still_live() -> pyo3::PyResult<()> { todo!("port tests/test_kaggle_registry_permissions.py::test_the_live_readers_are_still_live") }

