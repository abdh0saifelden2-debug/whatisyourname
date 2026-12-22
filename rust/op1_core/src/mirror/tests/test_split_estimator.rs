//! MIRROR of `tests/test_split_estimator.py`.
//! Tests for the split estimator (missing data vs hidden data).
//! 
//! Covers:
//!   - Missingness classifier
//!   - Missing data estimator (MICE + GP + Matrix Completion)
//!   - Hidden data estimator (Heckman + Pattern-Mixture + Bounds)
//!   - Full pipeline orchestration via run_estimation(imputer_method="split")
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Python class TestMissingnessClassifier
pub struct TestMissingnessClassifier {
    // TODO: fields from the Python implementation
}

impl TestMissingnessClassifier {
    /// python: def test_classify_returns_types_for_all_vars(self, sample_feature_table)
    pub fn r_test_classify_returns_types_for_all_vars(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestMissingnessClassifier.test_classify_returns_types_for_all_vars") }
    /// python: def test_fully_observed_variable_classified_as_observed(self, sample_feature_table)
    pub fn r_test_fully_observed_variable_classified_as_observed(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestMissingnessClassifier.test_fully_observed_variable_classified_as_observed") }
    /// python: def test_mnar_detection_for_disappearing_values(self, sample_feature_table)
    pub fn r_test_mnar_detection_for_disappearing_values(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestMissingnessClassifier.test_mnar_detection_for_disappearing_values") }
    /// python: def test_summary_counts_are_consistent(self, sample_feature_table)
    pub fn r_test_summary_counts_are_consistent(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestMissingnessClassifier.test_summary_counts_are_consistent") }
}

/// Python class TestMissingDataEstimator
pub struct TestMissingDataEstimator {
    // TODO: fields from the Python implementation
}

impl TestMissingDataEstimator {
    /// python: def test_mice_produces_estimates(self, sample_feature_table)
    pub fn r_test_mice_produces_estimates(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestMissingDataEstimator.test_mice_produces_estimates") }
    /// python: def test_estimates_have_confidence_scores(self, sample_feature_table)
    pub fn r_test_estimates_have_confidence_scores(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestMissingDataEstimator.test_estimates_have_confidence_scores") }
    /// python: def test_n_estimated_matches_actual(self, sample_feature_table)
    pub fn r_test_n_estimated_matches_actual(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestMissingDataEstimator.test_n_estimated_matches_actual") }
}

/// Python class TestHiddenDataEstimator
pub struct TestHiddenDataEstimator {
    // TODO: fields from the Python implementation
}

impl TestHiddenDataEstimator {
    /// python: def test_heckman_produces_estimates(self, sample_feature_table)
    pub fn r_test_heckman_produces_estimates(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestHiddenDataEstimator.test_heckman_produces_estimates") }
    /// python: def test_sensitivity_bounds_are_computed(self, sample_feature_table)
    pub fn r_test_sensitivity_bounds_are_computed(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestHiddenDataEstimator.test_sensitivity_bounds_are_computed") }
    /// python: def test_mnar_confidence_capped(self, sample_feature_table)
    pub fn r_test_mnar_confidence_capped(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestHiddenDataEstimator.test_mnar_confidence_capped") }
}

/// Python class TestSplitEstimationPipeline
pub struct TestSplitEstimationPipeline {
    // TODO: fields from the Python implementation
}

impl TestSplitEstimationPipeline {
    /// python: def test_run_estimation_with_split_method(self, sample_feature_table)
    pub fn r_test_run_estimation_with_split_method(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestSplitEstimationPipeline.test_run_estimation_with_split_method") }
    /// python: def test_pass1_fills_identities(self, sample_feature_table)
    pub fn r_test_pass1_fills_identities(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestSplitEstimationPipeline.test_pass1_fills_identities") }
    /// python: def test_coverage_improves_after_estimation(self, sample_feature_table)
    pub fn r_test_coverage_improves_after_estimation(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestSplitEstimationPipeline.test_coverage_improves_after_estimation") }
    /// python: def test_missingness_type_column_present(self, sample_feature_table)
    pub fn r_test_missingness_type_column_present(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestSplitEstimationPipeline.test_missingness_type_column_present") }
    /// python: def test_source_distinguishes_mar_and_mnar(self, sample_feature_table)
    pub fn r_test_source_distinguishes_mar_and_mnar(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestSplitEstimationPipeline.test_source_distinguishes_mar_and_mnar") }
    /// python: def test_legacy_bayesian_ridge_still_works(self, sample_feature_table)
    pub fn r_test_legacy_bayesian_ridge_still_works(&self) -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::TestSplitEstimationPipeline.test_legacy_bayesian_ridge_still_works") }
}

/// Build a realistic feature table with mixed missingness.
/// python: def sample_feature_table()
pub fn r_sample_feature_table() -> pyo3::PyResult<()> { todo!("port tests/test_split_estimator.py::sample_feature_table") }

