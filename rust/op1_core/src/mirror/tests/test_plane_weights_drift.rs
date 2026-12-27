//! MIRROR of `tests/test_plane_weights_drift.py`.
//! The plane-weight config and the live literal table drifted apart (R153).
//! 
//! The dashboard renders `config/scoring_weights.yml`'s `plane_weights` block as editable
//! fields, but the live plane weighting is `model_synergies.compute_plane_aware_weights`,
//! which uses its own module-level `_PLANE_WEIGHT_ADJUSTMENTS` table and never reads the
//! config. Measured: four of five planes agree exactly; the finance plane's `dtw_analogs`
//! is **1.0** in the YAML and **0.9** in the code.
//! 
//! This test does NOT force them to agree — which value is intended is a model decision
//! (rules 6-8), and picking one silently would move every normalised plane weight. It pins
//! the drift so it cannot grow unnoticed, and names every disagreement it finds.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _yaml_planes()
pub fn r__yaml_planes() -> pyo3::PyResult<()> { todo!("port tests/test_plane_weights_drift.py::_yaml_planes") }

/// (plane, model) pairs where the YAML value disagrees with the live table.
/// python: def _drift()
pub fn r__drift() -> pyo3::PyResult<()> { todo!("port tests/test_plane_weights_drift.py::_drift") }

/// No NEW disagreement between the dashboard's config and the running code.
/// python: def test_plane_weight_drift_has_not_grown()
pub fn r_test_plane_weight_drift_has_not_grown() -> pyo3::PyResult<()> { todo!("port tests/test_plane_weights_drift.py::test_plane_weight_drift_has_not_grown") }

/// If this fails, someone reconciled it — remove the entry from _KNOWN_DRIFT.
/// python: def test_the_known_drift_is_still_present()
pub fn r_test_the_known_drift_is_still_present() -> pyo3::PyResult<()> { todo!("port tests/test_plane_weights_drift.py::test_the_known_drift_is_still_present") }

/// The finding itself: `compute_plane_aware_weights` ignores the config block.
/// python: def test_the_live_table_is_what_runs_not_the_config()
pub fn r_test_the_live_table_is_what_runs_not_the_config() -> pyo3::PyResult<()> { todo!("port tests/test_plane_weights_drift.py::test_the_live_table_is_what_runs_not_the_config") }

