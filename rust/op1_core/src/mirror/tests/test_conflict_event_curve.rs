//! MIRROR of `tests/test_conflict_event_curve.py`.
//! The conflict event-score curve was NOT monotonic: 49 events scored above 50 (R183).
//! 
//! `_compute_intensity_score` builds `event_score` from a piecewise ramp whose own comment
//! names the anchors:
//! 
//!     0 events = 0,  10+ = 0.5,  50+ = 0.8,  200+ = 1.0
//! 
//! The middle piece was `0.5 + (events_30d - 10) / 80.0`. The ramp has to span the 40
//! events between its anchors (0.5 at 10 -> 0.8 at 50), i.e. slope 0.3/40 = 0.0075, but
//! 1/80 gave slope 0.0125. Measured on the function:
//! 
//!     events_30d=40 -> event_score 0.875
//!     events_30d=49 -> event_score 0.9875   <- nearly saturated
//!     events_30d=50 -> event_score 0.8000   <- DROPS back to the documented anchor
//!     events_30d=51 -> event_score 0.8013
//! 
//! so the published intensity FELL as the event count rose (0.219 at 49 events, 0.177 at
//! 50). Fixed to `0.5 + (events_30d - 10) * 0.3 / 40.0`, which hits both anchors and is
//! monotonic. The two recorded fixture values in `test_conflict_aggregation.py` moved with
//! it (`_FRAGILE_EVENTS` has 15 events, inside the corrected span): 0.358 -> 0.348 at
//! p=1 and 0.310 -> 0.303 at the default p=0.5.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Isolate the event dimension: no fatalities, no flags, no news.
/// python: def _score(events_30d)
pub fn r__score() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::_score") }

/// THE DEFECT: at 49 events the score was 0.219 and at 50 it was 0.177.
/// python: def test_the_published_score_never_falls_as_events_rise()
pub fn r_test_the_published_score_never_falls_as_events_rise() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_published_score_never_falls_as_events_rise") }

/// 0.5 at 10 events and 0.8 at 50 are what the ramp's comment promises.
/// python: def test_the_two_anchors_are_exact()
pub fn r_test_the_two_anchors_are_exact() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_two_anchors_are_exact") }

/// Pinned to the measured pre-fix numbers so a regression is obvious.
/// python: def test_the_old_cliff_values_are_gone()
pub fn r_test_the_old_cliff_values_are_gone() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_old_cliff_values_are_gone") }

/// 200+ events saturate the event term at 1.0, so the published score tops at _K.
/// python: def test_the_top_of_the_scale_still_reaches_one()
pub fn r_test_the_top_of_the_scale_still_reaches_one() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_top_of_the_scale_still_reaches_one") }

/// `supply_chain_risk_score` is NOT a field of ConflictRiskResult.
/// python: def test_the_geo_term_reads_only_a_field_the_result_actually_has()
pub fn r_test_the_geo_term_reads_only_a_field_the_result_actually_has() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_geo_term_reads_only_a_field_the_result_actually_has") }

/// Source-shape guard: the `hasattr(..., "supply_chain_risk_score")` branch is absent.
/// python: def test_the_dead_hasattr_branch_is_gone_from_the_source()
pub fn r_test_the_dead_hasattr_branch_is_gone_from_the_source() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_dead_hasattr_branch_is_gone_from_the_source") }

/// Measured: intensity 0.9 -> geo 0.45 (0.5 * intensity), the only geo term left.
/// python: def test_the_geo_term_is_the_intensity_fallback()
pub fn r_test_the_geo_term_is_the_intensity_fallback() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_geo_term_is_the_intensity_fallback") }

/// `compute_product_weighted_conflict_exposure` says it returns 0-1; it did not clamp.
/// python: def test_the_product_weighted_exposure_stays_in_the_documented_range()
pub fn r_test_the_product_weighted_exposure_stays_in_the_documented_range() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_the_product_weighted_exposure_stays_in_the_documented_range") }

/// violence_types is scoped to the 90-day window the classification keys on.
/// python: def test_an_old_state_based_event_does_not_label_a_quiet_country()
pub fn r_test_an_old_state_based_event_does_not_label_a_quiet_country() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_event_curve.py::test_an_old_state_based_event_does_not_label_a_quiet_country") }

