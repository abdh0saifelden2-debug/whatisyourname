//! MIRROR of `tests/test_config_strictness.py`.
//! Tests for strict YAML config loading.
//! 
//! ## Why this exists
//! 
//! `yaml.safe_load` keeps the **last** occurrence of a duplicated mapping key and
//! silently drops the earlier one. In a config file that means a whole block becomes
//! dead settings with no error, no warning, and no symptom other than a value being
//! absent.
//! 
//! This is not hypothetical: three duplicated top-level blocks in
//! `config/scoring_weights.yml` left **18 config keys** silently dead. A duplicate
//! check was added to that one loader -- but the other 14 config files had no
//! protection, which is what these tests pin down.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _write(tmp_path, body)
pub fn r__write() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::_write") }

/// Document the behaviour we are guarding against.
/// python: def test_plain_yaml_silently_drops_the_duplicate(tmp_path)
pub fn r_test_plain_yaml_silently_drops_the_duplicate() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_plain_yaml_silently_drops_the_duplicate") }

/// python: def test_strict_loader_rejects_top_level_duplicate(tmp_path)
pub fn r_test_strict_loader_rejects_top_level_duplicate() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_strict_loader_rejects_top_level_duplicate") }

/// Duplication inside a nested mapping must be caught too.
/// python: def test_strict_loader_rejects_nested_duplicate(tmp_path)
pub fn r_test_strict_loader_rejects_nested_duplicate() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_strict_loader_rejects_nested_duplicate") }

/// Callers catching ValueError keep working.
/// python: def test_duplicate_key_error_is_a_value_error()
pub fn r_test_duplicate_key_error_is_a_value_error() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_duplicate_key_error_is_a_value_error") }

/// python: def test_normal_config_loads(tmp_path)
pub fn r_test_normal_config_loads() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_normal_config_loads") }

/// Matches ``yaml.safe_load`` behaviour: an empty file is not an error.
/// python: def test_empty_file_returns_empty_dict(tmp_path)
pub fn r_test_empty_file_returns_empty_dict() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_empty_file_returns_empty_dict") }

/// python: def test_comment_only_file_returns_empty_dict(tmp_path)
pub fn r_test_comment_only_file_returns_empty_dict() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_comment_only_file_returns_empty_dict") }

/// Only a repeated *key in the same mapping* is a problem.
/// python: def test_repeated_values_across_sections_are_fine(tmp_path)
pub fn r_test_repeated_values_across_sections_are_fine() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_repeated_values_across_sections_are_fine") }

/// A list of records legitimately repeats keys within each element.
/// python: def test_list_of_mappings_with_same_keys_is_fine(tmp_path)
pub fn r_test_list_of_mappings_with_same_keys_is_fine() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_list_of_mappings_with_same_keys_is_fine") }

/// All config/*.yml must parse under the strict loader.
/// python: def test_every_shipped_config_loads()
pub fn r_test_every_shipped_config_loads() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_every_shipped_config_loads") }

/// The public accessor must keep working for every config name.
/// python: def test_load_config_api_returns_dicts_for_all_names()
pub fn r_test_load_config_api_returns_dicts_for_all_names() -> pyo3::PyResult<()> { todo!("port tests/test_config_strictness.py::test_load_config_api_returns_dicts_for_all_names") }

