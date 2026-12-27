//! MIRROR of `tests/test_config_leaves_read.py`.
//! Config leaves that no code path reads are a defect, not a curiosity (R127).
//! 
//! ## What this measures
//! 
//! `config/scoring_weights.yml` holds **273 leaves**. A leaf is *read* if some
//! `get_weight(...)` / `get_weight_block(...)` call names it, or names a block that
//! contains it (so `get_weight("monte_carlo")` covers `monte_carlo.n_paths`). The
//! scan resolves **aliases** (`from ... import get_weight as _gw`); without that it
//! inflates the unread count from 79 to 103.
//! 
//! Measured 2026-12-19: **79 of 273 leaves are unread**, clustered in
//! `model_regime_affinity` (24), `options_signals` (10), `cross_asset_signals` (10),
//! `event_calendar` (8), `scenario_engine` (6), `geographic_metrics` (5),
//! `complexity_signals` (5), `feature_normalization` (3), `recursive_aggregator` (3),
//! `financial_health` (2), `fuzzy_protection` (2), `model_routing` (1).
//! 
//! ## Why pin rather than fix
//! 
//! Wiring these changes model inputs — `model_regime_affinity` would move every
//! ensemble weight, and it covers only 4 of the 7 regimes the mixer actually
//! produces, so wiring it today would be wrong for 3 of them. Standing rules 6-8
//! require research, a donor comparison, and a plan before a model changes. So the
//! count is recorded and the fix is left to a plan — the same decision the dead
//! dataclass-field guard makes for the same reason.
//! 
//! ## Why a generated baseline
//! 
//! The baseline lives in `scoring_weights_unread_baseline.json` beside this test and
//! is produced by the **same kernel that checks it**, so the two cannot disagree.
//! A hand-maintained literal drifted three times in the sibling guard.
//! 
//! Regenerating is deliberate:
//! ``ALPHACODE_UPDATE_SCORING_WEIGHTS_BASELINE=1 pytest tests/test_config_leaves_read.py``
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Every dotted path a `get_weight`-style call names, alias-aware.
/// python: def _collect_used()
pub fn r__collect_used() -> pyo3::PyResult<()> { todo!("port tests/test_config_leaves_read.py::_collect_used") }

/// Flatten a YAML mapping to `dotted.path -> value`.
/// python: def _leaves(node, prefix)
pub fn r__leaves() -> pyo3::PyResult<()> { todo!("port tests/test_config_leaves_read.py::_leaves") }

/// Leaves no `get_weight` call can reach.
/// python: def _unread_leaves()
pub fn r__unread_leaves() -> pyo3::PyResult<()> { todo!("port tests/test_config_leaves_read.py::_unread_leaves") }

/// The guard: a NEW unread leaf fails here and names itself.
/// python: def test_unread_leaf_set_matches_the_generated_baseline()
pub fn r_test_unread_leaf_set_matches_the_generated_baseline() -> pyo3::PyResult<()> { todo!("port tests/test_config_leaves_read.py::test_unread_leaf_set_matches_the_generated_baseline") }

/// Proves the detector works: a leaf with a real caller must not be listed.
/// python: def test_the_scan_can_see_a_known_read_leaf()
pub fn r_test_the_scan_can_see_a_known_read_leaf() -> pyo3::PyResult<()> { todo!("port tests/test_config_leaves_read.py::test_the_scan_can_see_a_known_read_leaf") }

/// Proves the detector is discriminating in the other direction too.
/// python: def test_the_scan_flags_a_known_unread_block()
pub fn r_test_the_scan_flags_a_known_unread_block() -> pyo3::PyResult<()> { todo!("port tests/test_config_leaves_read.py::test_the_scan_flags_a_known_unread_block") }

/// R13: a detector that misses aliases over-reports.
/// python: def test_aliased_reads_are_counted()
pub fn r_test_aliased_reads_are_counted() -> pyo3::PyResult<()> { todo!("port tests/test_config_leaves_read.py::test_aliased_reads_are_counted") }

