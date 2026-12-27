//! MIRROR of `tests/test_metrics_registry.py`.
//! The metric registry must match what the code actually computes (O6).
//! 
//! Donor principle: `microsoft/qlib/contrib/evaluate.py::risk_analysis` owns the metric
//! definitions in one function and makes the convention a parameter, so the same quantity
//! cannot be computed two different ways in two places.
//! 
//! **The failure this guards against is a hand-written list.** The plan
//! (`plans/o6-o7-analysis-record-and-metrics-registry-plan.md` Pass 4) flagged it: a
//! registry typed by hand would drift from reality on day one. So the tests here
//! **derive** the vocabulary from a live `prediction_ledger._bucket` call and fail when a
//! metric appears that the registry does not describe.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _rows()
pub fn r__rows() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::_rows") }

/// The real vocabulary, taken from an actual `_bucket` result.
/// python: def live_bucket_names()
pub fn r_live_bucket_names() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::live_bucket_names") }

/// A metric the code emits but the registry does not describe is a silent gap.
/// python: def test_every_live_bucket_metric_is_registered()
pub fn r_test_every_live_bucket_metric_is_registered() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_every_live_bucket_metric_is_registered") }

/// And the reverse: the registry must not claim metrics `_bucket` never returns.
/// python: def test_registry_bucket_set_matches_reality_both_ways()
pub fn r_test_registry_bucket_set_matches_reality_both_ways() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_registry_bucket_set_matches_reality_both_ways") }

/// Pin the measured set, so a change is visible rather than absorbed.
/// python: def test_the_measured_vocabulary_is_what_we_expect()
pub fn r_test_the_measured_vocabulary_is_what_we_expect() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_the_measured_vocabulary_is_what_we_expect") }

/// A spec with an empty unit or description is not a description.
/// python: def test_every_spec_is_fully_described()
pub fn r_test_every_spec_is_fully_described() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_every_spec_is_fully_described") }

/// `mae` is in the target's units; `coverage` is a ratio. Mixing them is a bug.
/// python: def test_units_are_not_silently_comparable()
pub fn r_test_units_are_not_silently_comparable() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_units_are_not_silently_comparable") }

/// A sample-size count must always be reported, or accounting becomes lossy.
/// python: def test_counts_are_never_support_gated()
pub fn r_test_counts_are_never_support_gated() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_counts_are_never_support_gated") }

/// Matches `plans/n-real-obs-gating-plan.md` R3, which lists them explicitly.
/// python: def test_sequence_metrics_are_not_support_gated()
pub fn r_test_sequence_metrics_are_not_support_gated() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_sequence_metrics_are_not_support_gated") }

/// The drift is documented, not erased.
/// python: def test_qlib_aliases_are_recorded_without_renaming()
pub fn r_test_qlib_aliases_are_recorded_without_renaming() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_qlib_aliases_are_recorded_without_renaming") }

/// python: def test_describe_is_a_lookup_not_a_fabrication()
pub fn r_test_describe_is_a_lookup_not_a_fabrication() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_describe_is_a_lookup_not_a_fabrication") }

/// python: def test_support_gated_set_excludes_the_measured_counts()
pub fn r_test_support_gated_set_excludes_the_measured_counts() -> pyo3::PyResult<()> { todo!("port tests/test_metrics_registry.py::test_support_gated_set_excludes_the_measured_counts") }

