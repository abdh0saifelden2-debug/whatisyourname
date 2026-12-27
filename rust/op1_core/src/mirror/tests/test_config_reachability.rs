//! MIRROR of `tests/test_config_reachability.py`.
//! Every config file must actually be loaded (F18).
//! 
//! Found by the F18 triage (`plans/f18-config-leaf-triage.md`): `config/country_survival_rules.yml`
//! was never loaded, and its own header claimed
//! 
//!     # These thresholds are loaded by operator1/analysis/survival_mode.py
//! 
//! while that module loads `country_protection_rules.yml` instead (`survival_mode.py:781`, and its
//! module docstring says so). So the file documented a wiring that did not exist — the same defect
//! class as F09/F11/F24: a declaration nothing enforces.
//! 
//! Deleting it blind would have been wrong too: four thresholds existed only there
//! (`extreme_policy_rate` plus three `proxy_triggers`). They were moved into
//! `country_protection_rules.yml` under `country_survival_secondary` before the file was removed.
//! 
//! This test makes the general defect mechanical: a YAML file under `config/` that no code path
//! loads is a failure, not a curiosity.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _config_names()
pub fn r__config_names() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::_config_names") }

/// Every string literal anywhere in our Python, as a cheap 'is this name mentioned' set.
/// python: def _string_literals()
pub fn r__string_literals() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::_string_literals") }

/// A config file no code names is dead config.
/// python: def test_every_config_file_is_referenced_by_code()
pub fn r_test_every_config_file_is_referenced_by_code() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::test_every_config_file_is_referenced_by_code") }

/// An exemption without a named loader is an unreviewed hole.
/// python: def test_exempted_config_files_name_their_loader()
pub fn r_test_exempted_config_files_name_their_loader() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::test_exempted_config_files_name_their_loader") }

/// `country_survival_rules.yml` was dead and its header was false; do not resurrect it.
/// python: def test_the_deleted_file_stays_deleted()
pub fn r_test_the_deleted_file_stays_deleted() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::test_the_deleted_file_stays_deleted") }

/// The four thresholds that existed ONLY in the dead file must still exist somewhere.
/// python: def test_rescued_thresholds_survive_in_the_live_file()
pub fn r_test_rescued_thresholds_survive_in_the_live_file() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::test_rescued_thresholds_survive_in_the_live_file") }

/// A threshold without its comparison operator is not a rule.
/// python: def test_rescued_triggers_declare_their_operators()
pub fn r_test_rescued_triggers_declare_their_operators() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::test_rescued_triggers_declare_their_operators") }

/// An entry in `_KNOWN_DEAD` must explain why it was not simply deleted.
/// python: def test_known_dead_files_record_a_reason()
pub fn r_test_known_dead_files_record_a_reason() -> pyo3::PyResult<()> { todo!("port tests/test_config_reachability.py::test_known_dead_files_record_a_reason") }

