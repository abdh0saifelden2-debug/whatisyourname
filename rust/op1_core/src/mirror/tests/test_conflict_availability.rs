//! MIRROR of `tests/test_conflict_availability.py`.
//! Missing data is not peace: exclude and renormalise, do not count a zero.
//! 
//! The conflict score is defined on 0-1 where 0 means *peace*. UCDP events,
//! fatalities and GDELT news all defaulted to ``0`` when their API was skipped,
//! rate-limited or failed -- so "we could not measure this" and "we measured none"
//! produced the identical number. That is the INFORM anti-pattern: INFORM excludes
//! a missing indicator from its dimension and renormalises the remaining weights; it
//! never counts a missing value as 0.
//! 
//! The consequence here was concrete. Ukraine is on the static active-war list. With
//! both APIs skipped (exactly what ``skip_ucdp=True, skip_gdelt=True`` does, and what
//! several tests call), the score was:
//! 
//!     power_mean([0, 0, 0.60, 0], [0.40, 0.20, 0.25, 0.15], 0.5) = 0.038
//! 
//! An active war scored 0.038 because three fabricated zeros drowned the one signal
//! that was actually known. With the fix, an unavailable dimension is dropped and
//! the weights renormalised over what remains:
//! 
//!     power_mean([0.60], [0.25], 0.5) = 0.60
//! 
//! This is the same active war, scored from the only evidence that exists.
//! 
//! The change is invisible when every source answers (the default), because nothing
//! is excluded -- verified below against the pre-existing fixture values.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// An active war assessed with no API data must not be diluted to ~0.04.
/// python: def test_unavailable_dimensions_are_excluded_not_zeroed()
pub fn r_test_unavailable_dimensions_are_excluded_not_zeroed() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_unavailable_dimensions_are_excluded_not_zeroed") }

/// Reproduce the old number so the fix is demonstrably non-vacuous.
/// python: def test_negative_control_the_old_all_zero_aggregation()
pub fn r_test_negative_control_the_old_all_zero_aggregation() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_negative_control_the_old_all_zero_aggregation") }

/// With both APIs unavailable the score is exactly the static-flag score.
/// python: def test_flags_only_reduces_to_the_flag_score()
pub fn r_test_flags_only_reduces_to_the_flag_score() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_flags_only_reduces_to_the_flag_score") }

/// Every pre-existing caller passes no availability flags and is unaffected.
/// python: def test_defaults_are_fully_available_and_reproduce_the_prior_scores()
pub fn r_test_defaults_are_fully_available_and_reproduce_the_prior_scores() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_defaults_are_fully_available_and_reproduce_the_prior_scores") }

/// The whole point: a known zero and an unknown have different scores.
/// python: def test_measured_zero_is_not_the_same_as_unavailable()
pub fn r_test_measured_zero_is_not_the_same_as_unavailable() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_measured_zero_is_not_the_same_as_unavailable") }

/// python: def test_dropping_only_ucdp_renormalises_the_remaining_three()
pub fn r_test_dropping_only_ucdp_renormalises_the_remaining_three() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_dropping_only_ucdp_renormalises_the_remaining_three") }

/// python: def test_dropping_only_gdelt_renormalises_the_remaining_three()
pub fn r_test_dropping_only_gdelt_renormalises_the_remaining_three() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_dropping_only_gdelt_renormalises_the_remaining_three") }

/// python: def test_the_score_stays_bounded_under_every_availability_combination()
pub fn r_test_the_score_stays_bounded_under_every_availability_combination() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_the_score_stays_bounded_under_every_availability_combination") }

/// The static flags need no API, so the aggregator is never handed nothing.
/// python: def test_at_least_one_dimension_always_remains()
pub fn r_test_at_least_one_dimension_always_remains() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_at_least_one_dimension_always_remains") }

/// `None` (not measured) must be distinguishable from `[]` (measured, none).
/// python: def test_ucdp_returns_none_for_an_unknown_country_rather_than_empty()
pub fn r_test_ucdp_returns_none_for_an_unknown_country_rather_than_empty() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_ucdp_returns_none_for_an_unknown_country_rather_than_empty") }

/// The declared return type must include None, or callers get no signal.
/// python: def test_ucdp_signature_allows_none()
pub fn r_test_ucdp_signature_allows_none() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_ucdp_signature_allows_none") }

/// python: def test_gdelt_reports_unavailable_for_an_empty_country_name()
pub fn r_test_gdelt_reports_unavailable_for_an_empty_country_name() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_gdelt_reports_unavailable_for_an_empty_country_name") }

/// Every return path must carry the key, so callers can branch on it.
/// python: def test_gdelt_always_returns_the_available_key()
pub fn r_test_gdelt_always_returns_the_available_key() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_gdelt_always_returns_the_available_key") }

/// python: def test_skip_flags_mark_the_dimensions_unavailable()
pub fn r_test_skip_flags_mark_the_dimensions_unavailable() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_skip_flags_mark_the_dimensions_unavailable") }

/// Ukraine with both APIs skipped is still recognisably a war.
/// python: def test_an_active_war_scores_from_static_evidence_when_apis_are_skipped()
pub fn r_test_an_active_war_scores_from_static_evidence_when_apis_are_skipped() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_an_active_war_scores_from_static_evidence_when_apis_are_skipped") }

/// No flags and no data is genuinely zero, not an absence of measurement.
/// python: def test_a_peaceful_country_with_no_data_still_scores_zero()
pub fn r_test_a_peaceful_country_with_no_data_still_scores_zero() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_a_peaceful_country_with_no_data_still_scores_zero") }

/// python: def test_to_dict_exposes_availability()
pub fn r_test_to_dict_exposes_availability() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_to_dict_exposes_availability") }

/// A rate-limited GDELT must not inflate the confidence score.
/// python: def test_a_failed_gdelt_call_does_not_count_as_a_source(monkeypatch)
pub fn r_test_a_failed_gdelt_call_does_not_count_as_a_source() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_a_failed_gdelt_call_does_not_count_as_a_source") }

/// python: def test_a_successful_gdelt_call_does_count_as_a_source(monkeypatch)
pub fn r_test_a_successful_gdelt_call_does_count_as_a_source() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_a_successful_gdelt_call_does_count_as_a_source") }

/// Back-compat: an older/mocked dict lacking `available` must not read as a
/// python: def test_a_gdelt_response_without_the_key_is_treated_as_available(monkeypatch)
pub fn r_test_a_gdelt_response_without_the_key_is_treated_as_available() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_a_gdelt_response_without_the_key_is_treated_as_available") }

/// A non-None return -- even an empty list -- means UCDP answered.
/// python: def test_a_mocked_ucdp_event_list_counts_as_available(monkeypatch)
pub fn r_test_a_mocked_ucdp_event_list_counts_as_available() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_a_mocked_ucdp_event_list_counts_as_available") }

/// python: def test_a_failed_ucdp_fetch_is_not_measured(monkeypatch)
pub fn r_test_a_failed_ucdp_fetch_is_not_measured() -> pyo3::PyResult<()> { todo!("port tests/test_conflict_availability.py::test_a_failed_ucdp_fetch_is_not_measured") }

