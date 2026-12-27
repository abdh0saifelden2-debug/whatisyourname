//! MIRROR of `operator1/features/complexity_signals.py`.
//! Information theory / complexity signals for time-series predictability.
//! 
//! Features:
//!   1. sample_entropy_21d: Regularity measure (Richman & Moorman 2000)
//!   2. approx_entropy_price: Price predictability (Pincus 1991, PNAS)
//!   3. lz_complexity: Randomness measure (Lempel & Ziv 1976)
//!   4. perm_entropy_21d: Ordinal pattern entropy (Bandt & Pompe 2002, PRL)
//! 
//! These features tell temporal models HOW predictable a series is, enabling
//! adaptive confidence: high entropy = low predictability = wider conformal bands.
//! 
//! Implementation inlined from raphaelvallat/antropy (367 stars) and
//! blue-yonder/tsfresh (9,183 stars) to avoid adding dependencies.
//! 
//! Pipeline step: Step 5i.8 (after behavioral_signals, before feature_normalization)
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Sample entropy (Richman & Moorman 2000).
/// python: def _sample_entropy(x, order, r)
pub fn r__sample_entropy() -> pyo3::PyResult<()> { todo!("port operator1/features/complexity_signals.py::_sample_entropy") }

/// Approximate entropy (Pincus 1991).
/// python: def _approx_entropy(x, order, r)
pub fn r__approx_entropy() -> pyo3::PyResult<()> { todo!("port operator1/features/complexity_signals.py::_approx_entropy") }

/// Lempel-Ziv 1976 complexity.
/// python: def _lz_complexity(binary_string, normalize)
pub fn r__lz_complexity() -> pyo3::PyResult<()> { todo!("port operator1/features/complexity_signals.py::_lz_complexity") }

/// Permutation entropy (Bandt & Pompe 2002).
/// python: def _perm_entropy(x, order, delay, normalize)
pub fn r__perm_entropy() -> pyo3::PyResult<()> { todo!("port operator1/features/complexity_signals.py::_perm_entropy") }

/// Compute information-theoretic complexity features.
/// python: def compute_complexity_signals(cache, window, price_window)
pub fn r_compute_complexity_signals() -> pyo3::PyResult<()> { todo!("port operator1/features/complexity_signals.py::compute_complexity_signals") }

