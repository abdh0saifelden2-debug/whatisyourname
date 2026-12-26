//! MIRROR of `tests/test_sector_thresholds_drift.py`.
//! A dead duplicate of the sector-threshold table, and it has drifted (R177).
//! 
//! `operator1/models/monte_carlo.py` carries `SECTOR_SURVIVAL_OVERRIDES` (line 222) and
//! `get_sector_aware_thresholds` (line 241, 0 callers). That is a **second copy** of the
//! sector overrides the live config owns in
//! `config/scoring_weights.yml` -> `survival_thresholds.sector_overrides`, applied by
//! `ThresholdRegistry._compose` (threshold_registry.py:172-185).
//! 
//! Measured value for value:
//! 
//!     technology            dead table: debt_to_equity_abs 5.0   YAML: debt_to_equity 4.0
//!     communication ...     dead table: 5.0                    YAML: (absent -> base 3.0)
//! 
//! The live registry returns **4.0** for technology, so the dead table holds the wrong
//! number. **The key SHAPE differs too:** the dead table uses space-separated sector names
//! (`communication services`), the YAML uses underscores (`communication_services`), so a
//! lookup against either misses the other.
//! 
//! This test does NOT force them to agree -- honouring the dead table would move the
//! technology survival threshold from 4.0 to 5.0, which is a survival-trigger behaviour
//! change (rules 6-8). It pins the drift so a NEW disagreement cannot appear unnoticed,
//! and names every one it finds, exactly as `test_plane_weights_drift.py` does for R153.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _yaml_sector_overrides()
pub fn r__yaml_sector_overrides() -> pyo3::PyResult<()> { todo!("port tests/test_sector_thresholds_drift.py::_yaml_sector_overrides") }

/// python: def _dead_table()
pub fn r__dead_table() -> pyo3::PyResult<()> { todo!("port tests/test_sector_thresholds_drift.py::_dead_table") }

/// (sector, field) pairs where the dead table disagrees with the live YAML.
/// python: def _drift()
pub fn r__drift() -> pyo3::PyResult<()> { todo!("port tests/test_sector_thresholds_drift.py::_drift") }

/// The recorded disagreement: technology debt/equity 5.0 (dead) vs 4.0 (live).
/// python: def test_the_known_drift_is_still_present()
pub fn r_test_the_known_drift_is_still_present() -> pyo3::PyResult<()> { todo!("port tests/test_sector_thresholds_drift.py::test_the_known_drift_is_still_present") }

/// Which of the two copies actually runs -- asserted, so the drift is not academic.
/// python: def test_the_live_registry_uses_the_yaml_value_not_the_dead_table()
pub fn r_test_the_live_registry_uses_the_yaml_value_not_the_dead_table() -> pyo3::PyResult<()> { todo!("port tests/test_sector_thresholds_drift.py::test_the_live_registry_uses_the_yaml_value_not_the_dead_table") }

/// Space-separated in the dead table, underscored in the YAML.
/// python: def test_the_two_tables_use_different_key_shapes()
pub fn r_test_the_two_tables_use_different_key_shapes() -> pyo3::PyResult<()> { todo!("port tests/test_sector_thresholds_drift.py::test_the_two_tables_use_different_key_shapes") }

/// RECORDED: `get_sector_aware_thresholds` is unreferenced.
/// python: def test_the_reader_function_has_no_caller()
pub fn r_test_the_reader_function_has_no_caller() -> pyo3::PyResult<()> { todo!("port tests/test_sector_thresholds_drift.py::test_the_reader_function_has_no_caller") }

