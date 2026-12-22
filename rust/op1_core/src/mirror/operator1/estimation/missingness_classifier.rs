//! MIRROR of `operator1/estimation/missingness_classifier.py`.
//! Missingness classifier -- routes NaN values to the correct estimator.
//! 
//! Classifies each missing value as one of:
//!   - ``"mcar"`` (Missing Completely At Random): structural data gap,
//!     missingness unrelated to any variable.
//!   - ``"mar"`` (Missing At Random): missingness depends on *observed*
//!     variables but not on the missing value itself.
//!   - ``"mnar"`` (Missing Not At Random): missingness depends on the
//!     missing value itself -- company is likely hiding data.
//! 
//! The classification drives which estimator handles the imputation:
//!   - MCAR / MAR  -> ``missing_data_estimator.py`` (MICE + GP + Matrix Completion)
//!   - MNAR        -> ``hidden_data_estimator.py`` (Heckman + Pattern-Mixture + Bounds)
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Per-variable missingness classification for the full feature table.
pub struct MissingnessClassification {
    // TODO: fields from the Python implementation
}

impl MissingnessClassification {
    /// python: def mar_mask(self, var, df)
    pub fn r_mar_mask(&self) -> pyo3::PyResult<()> { todo!("port operator1/estimation/missingness_classifier.py::MissingnessClassification.mar_mask") }
    /// python: def mnar_mask(self, var, df)
    pub fn r_mnar_mask(&self) -> pyo3::PyResult<()> { todo!("port operator1/estimation/missingness_classifier.py::MissingnessClassification.mnar_mask") }
}

/// Compute the fraction of non-null values per variable.
/// python: def _compute_peer_coverage(df, variables)
pub fn r__compute_peer_coverage() -> pyo3::PyResult<()> { todo!("port operator1/estimation/missingness_classifier.py::_compute_peer_coverage") }

/// Detect rows where a previously-reported value suddenly vanishes.
/// python: def _detect_reporting_disappearance(series, lookback)
pub fn r__detect_reporting_disappearance() -> pyo3::PyResult<()> { todo!("port operator1/estimation/missingness_classifier.py::_detect_reporting_disappearance") }

/// Detect rows where a variable might be hidden via aggregation.
/// python: def _detect_suspicious_aggregation(df, var)
pub fn r__detect_suspicious_aggregation() -> pyo3::PyResult<()> { todo!("port operator1/estimation/missingness_classifier.py::_detect_suspicious_aggregation") }

/// Classify why each value is missing in the feature table.
/// python: def classify_missingness(df, variables, peer_coverage)
pub fn r_classify_missingness() -> pyo3::PyResult<()> { todo!("port operator1/estimation/missingness_classifier.py::classify_missingness") }

