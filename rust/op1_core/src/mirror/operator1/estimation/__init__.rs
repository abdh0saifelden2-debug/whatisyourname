//! MIRROR of `operator1/estimation/__init__.py`.
//! Post-cache estimation and imputation engine.
//! 
//! Supports three imputer backends (configured via ``global_config.yml``
//! key ``estimation_imputer``):
//! 
//!   - ``"split"`` (default): Classifies missingness as MAR or MNAR,
//!     then routes to specialized estimators:
//!       * MAR: MICE + Gaussian Process + Matrix Completion ensemble
//!       * MNAR: Heckman Selection + Pattern-Mixture + Sensitivity Bounds + GAIN
//!   - ``"bayesian_ridge"``: Legacy per-variable BayesianRidge (linear)
//!   - ``"vae"``: Legacy Variational Autoencoder (nonlinear, requires torch)
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Select numeric, non-flag columns with decent coverage for estimation features.
/// python: def select_feature_columns(df, target_vars, max_features, min_coverage)
pub fn r_select_feature_columns() -> pyo3::PyResult<()> { todo!("port operator1/estimation/__init__.py::select_feature_columns") }

