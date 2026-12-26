//! MIRROR of `tests/test_particle_filter_band.py`.
//! R96: the particle filter must publish the band it computes.
//! 
//! `fit_particle_filter` documented "Uses a swarm of particles to represent the state
//! distribution", and `particle_filter.predict_next_step` implements a proper p5..p95
//! band -- but that helper is called by nothing, and the production fit loop collapsed
//! the swarm to a single weighted mean (`forecasts[step] = np.average(...)`). The one
//! model whose output IS a distribution published a point estimate, and
//! `ModelMetrics.quantile_forecasts` (which `prediction_aggregator.py:3635` reads to
//! widen intervals) stayed None.
//! 
//! These tests fail against the pre-fix fit loop.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _walk(n, seed)
pub fn r__walk() -> pyo3::PyResult<()> { todo!("port tests/test_particle_filter_band.py::_walk") }

/// Pre-fix this was None: the swarm was averaged and discarded.
/// python: def test_particle_filter_publishes_quantile_forecasts()
pub fn r_test_particle_filter_publishes_quantile_forecasts() -> pyo3::PyResult<()> { todo!("port tests/test_particle_filter_band.py::test_particle_filter_publishes_quantile_forecasts") }

/// P05 <= P25 <= P50 <= P75 <= P95 -- a crossed band would be unreadable.
/// python: def test_the_band_is_monotonic()
pub fn r_test_the_band_is_monotonic() -> pyo3::PyResult<()> { todo!("port tests/test_particle_filter_band.py::test_the_band_is_monotonic") }

/// The R39 class: a point outside its interval. Enforced, not assumed.
/// python: def test_the_point_forecast_lies_inside_its_own_band()
pub fn r_test_the_point_forecast_lies_inside_its_own_band() -> pyo3::PyResult<()> { todo!("port tests/test_particle_filter_band.py::test_the_point_forecast_lies_inside_its_own_band") }

/// A zero-width band would mean the swarm collapsed -- worse than no band.
/// python: def test_the_band_is_not_degenerate()
pub fn r_test_the_band_is_not_degenerate() -> pyo3::PyResult<()> { todo!("port tests/test_particle_filter_band.py::test_the_band_is_not_degenerate") }

