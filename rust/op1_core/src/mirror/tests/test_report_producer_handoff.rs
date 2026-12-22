//! MIRROR of `tests/test_report_producer_handoff.py`.
//! R196-R201 -- producers computed values that never reached the report.
//! 
//! Each case had the same shape: the analyzer did the work, the report rendered a
//! block, and the value was lost in between because a serializer dropped the field
//! or the reader used a name nothing writes.
//! 
//! * R196 ``FrequencyFusionResult.to_profile_dict`` omitted five fields including
//!   ``cross_freq_momentum_score``, so the Cross-Frequency Momentum block (gated
//!   on that score) and the cointegration ECT could never render.
//! * R197 the Monte Carlo block read ``predictions.monte_carlo`` (never written)
//!   and then ``n_scenarios``/``p5``/``p50``/``p95`` against a section that
//!   exposes ``n_paths`` and the survival-probability percentiles.
//! * R198 the reverse-stress block gated on ``converged``/``shocks``/``distance``;
//!   the producer stores one shock per variable plus ``triggered_variable``.
//! * R199 survival episodes counted one day too many per episode, because the
//!   ``diff == -1`` marker is the first row back OUT of survival.
//! * R200 ``SignalICResult.to_dict`` omitted ``signal_speeds`` while the report
//!   read a singular ``signal_speed``.
//! * R201 the fuzzy-protection dict was built from three cache columns and
//!   dropped ``economic_score``/``policy_score``, so two of the three dimension
//!   rows always rendered N/A.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Python class _StubLLM
pub struct _StubLLM {
    // TODO: fields from the Python implementation
}

impl _StubLLM {
    /// python: def generate_report(self, profile_json)
    pub fn r_generate_report(&self) -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::_StubLLM.generate_report") }
}

/// python: def test_fusion_serialises_momentum_and_ect()
pub fn r_test_fusion_serialises_momentum_and_ect() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_fusion_serialises_momentum_and_ect") }

/// python: def test_momentum_block_renders_from_the_serialised_result()
pub fn r_test_momentum_block_renders_from_the_serialised_result() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_momentum_block_renders_from_the_serialised_result") }

/// python: def test_momentum_block_absent_when_no_score()
pub fn r_test_momentum_block_absent_when_no_score() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_momentum_block_absent_when_no_score") }

/// python: def test_cointegration_renders_the_ect()
pub fn r_test_cointegration_renders_the_ect() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_cointegration_renders_the_ect") }

/// python: def _mc(**over)
pub fn r__mc() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::_mc") }

/// python: def test_monte_carlo_block_renders_from_the_real_section()
pub fn r_test_monte_carlo_block_renders_from_the_real_section() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_monte_carlo_block_renders_from_the_real_section") }

/// python: def test_monte_carlo_block_hidden_when_unavailable()
pub fn r_test_monte_carlo_block_hidden_when_unavailable() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_monte_carlo_block_hidden_when_unavailable") }

/// The old location (under `predictions`) never rendered anything.
/// python: def test_monte_carlo_block_absent_without_the_section()
pub fn r_test_monte_carlo_block_absent_without_the_section() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_monte_carlo_block_absent_without_the_section") }

/// python: def _scenario(rev)
pub fn r__scenario() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::_scenario") }

/// python: def test_reverse_stress_renders_the_real_shock_keys()
pub fn r_test_reverse_stress_renders_the_real_shock_keys() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_reverse_stress_renders_the_real_shock_keys") }

/// python: def test_reverse_stress_hidden_when_not_available()
pub fn r_test_reverse_stress_hidden_when_not_available() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_reverse_stress_hidden_when_not_available") }

/// python: def _sv(flags)
pub fn r__sv() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::_sv") }

/// python: def test_mid_sample_episode_is_not_one_day_long()
pub fn r_test_mid_sample_episode_is_not_one_day_long() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_mid_sample_episode_is_not_one_day_long") }

/// python: def test_end_of_sample_episode_unchanged()
pub fn r_test_end_of_sample_episode_unchanged() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_end_of_sample_episode_unchanged") }

/// python: def test_all_survival_counts_every_row()
pub fn r_test_all_survival_counts_every_row() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_all_survival_counts_every_row") }

/// python: def test_two_episodes_each_counted_correctly()
pub fn r_test_two_episodes_each_counted_correctly() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_two_episodes_each_counted_correctly") }

/// The invariant the off-by-one broke: episodes must tile the flagged days.
/// python: def test_episode_lengths_sum_to_survival_days()
pub fn r_test_episode_lengths_sum_to_survival_days() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_episode_lengths_sum_to_survival_days") }

/// python: def test_signal_ic_serialises_signal_speeds()
pub fn r_test_signal_ic_serialises_signal_speeds() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_signal_ic_serialises_signal_speeds") }

/// python: def test_signal_ic_section_renders_the_speed_column()
pub fn r_test_signal_ic_section_renders_the_speed_column() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_signal_ic_section_renders_the_speed_column") }

/// python: def test_fuzzy_section_renders_economic_and_policy_rows()
pub fn r_test_fuzzy_section_renders_economic_and_policy_rows() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_fuzzy_section_renders_economic_and_policy_rows") }

/// python: def test_fuzzy_section_shows_na_only_when_the_score_is_missing()
pub fn r_test_fuzzy_section_shows_na_only_when_the_score_is_missing() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_fuzzy_section_shows_na_only_when_the_score_is_missing") }

/// python: def test_signal_ic_serialises_the_weak_signals_list()
pub fn r_test_signal_ic_serialises_the_weak_signals_list() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_signal_ic_serialises_the_weak_signals_list") }

/// python: def test_signal_ic_section_renders_the_weak_signal_names()
pub fn r_test_signal_ic_section_renders_the_weak_signal_names() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_signal_ic_section_renders_the_weak_signal_names") }

/// Cache-free chain: result -> to_profile_dict -> rendered section.
/// python: def test_weak_signals_reach_the_section_end_to_end()
pub fn r_test_weak_signals_reach_the_section_end_to_end() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_weak_signals_reach_the_section_end_to_end") }

/// python: def _moat_profile(moat)
pub fn r__moat_profile() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::_moat_profile") }

/// python: def test_moat_renders_the_real_component_breakdown()
pub fn r_test_moat_renders_the_real_component_breakdown() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_moat_renders_the_real_component_breakdown") }

/// No analyzer computes a lifespan, so the line must not appear.
/// python: def test_moat_durability_line_absent_without_the_phantom_key()
pub fn r_test_moat_durability_line_absent_without_the_phantom_key() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_moat_durability_line_absent_without_the_phantom_key") }

/// score defaults to 0 and the chain maps 0 into HOLD/Low, so an empty
/// python: def test_recommendation_with_no_inputs_is_not_hold()
pub fn r_test_recommendation_with_no_inputs_is_not_hold() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_recommendation_with_no_inputs_is_not_hold") }

/// A genuine +1/-1 tie is a HOLD -- the guard must not swallow it.
/// python: def test_recommendation_still_holds_when_factors_balance()
pub fn r_test_recommendation_still_holds_when_factors_balance() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_recommendation_still_holds_when_factors_balance") }

/// python: def test_appendix_states_the_runs_real_path_count()
pub fn r_test_appendix_states_the_runs_real_path_count() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_appendix_states_the_runs_real_path_count") }

/// python: def test_appendix_does_not_invent_the_default_count()
pub fn r_test_appendix_does_not_invent_the_default_count() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_appendix_does_not_invent_the_default_count") }

/// python: def test_identity_carries_the_dividend_history_years()
pub fn r_test_identity_carries_the_dividend_history_years() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_identity_carries_the_dividend_history_years") }

/// python: def test_six_dividend_heritage_renders_after_the_identity_handoff()
pub fn r_test_six_dividend_heritage_renders_after_the_identity_handoff() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_six_dividend_heritage_renders_after_the_identity_handoff") }

/// python: def test_six_section_is_quiet_without_the_history()
pub fn r_test_six_section_is_quiet_without_the_history() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_six_section_is_quiet_without_the_history") }

/// python: def _snapshot(currency)
pub fn r__snapshot() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::_snapshot") }

/// python: def test_snapshot_amounts_use_the_listing_currency()
pub fn r_test_snapshot_amounts_use_the_listing_currency() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_snapshot_amounts_use_the_listing_currency") }

/// python: def test_snapshot_amounts_are_unitless_without_a_currency()
pub fn r_test_snapshot_amounts_are_unitless_without_a_currency() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_snapshot_amounts_are_unitless_without_a_currency") }

/// Previously the <1e6 branch dropped the symbol, mixing units per column.
/// python: def test_snapshot_small_amount_keeps_the_same_unit()
pub fn r_test_snapshot_small_amount_keeps_the_same_unit() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_snapshot_small_amount_keeps_the_same_unit") }

/// python: def test_dcf_rows_use_the_listing_currency()
pub fn r_test_dcf_rows_use_the_listing_currency() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_dcf_rows_use_the_listing_currency") }

/// python: def test_triage_cash_runway_uses_the_listing_currency()
pub fn r_test_triage_cash_runway_uses_the_listing_currency() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_triage_cash_runway_uses_the_listing_currency") }

/// python: def test_triage_debt_section_uses_the_listing_currency()
pub fn r_test_triage_debt_section_uses_the_listing_currency() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_triage_debt_section_uses_the_listing_currency") }

/// python: def _full_profile()
pub fn r__full_profile() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::_full_profile") }

/// profile_schema reports a None section as an issue, so the report must
/// python: def test_report_survives_a_none_section()
pub fn r_test_report_survives_a_none_section() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_report_survives_a_none_section") }

/// A section that raises must leave a placeholder, not kill the report.
/// python: def test_one_failing_section_does_not_remove_the_others(monkeypatch)
pub fn r_test_one_failing_section_does_not_remove_the_others() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_one_failing_section_does_not_remove_the_others") }

/// python: def test_baseline_report_still_builds()
pub fn r_test_baseline_report_still_builds() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_baseline_report_still_builds") }

/// The auto-patch dict used to call every builder eagerly, outside the
/// python: def test_llm_validation_patch_builders_are_deferred(tmp_path)
pub fn r_test_llm_validation_patch_builders_are_deferred() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_llm_validation_patch_builders_are_deferred") }

/// python: def test_generate_report_survives_none_sections_on_the_llm_path(tmp_path)
pub fn r_test_generate_report_survives_none_sections_on_the_llm_path() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_generate_report_survives_none_sections_on_the_llm_path") }

/// volatility_21d is the std of DAILY returns; calling it annualised
/// python: def test_snapshot_labels_volatility_as_daily()
pub fn r_test_snapshot_labels_volatility_as_daily() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_snapshot_labels_volatility_as_daily") }

/// python: def test_chart_axis_is_not_labelled_annualised()
pub fn r_test_chart_axis_is_not_labelled_annualised() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_chart_axis_is_not_labelled_annualised") }

/// The chart labels hardcoded "$"; the profile knows identity.currency.
/// python: def test_chart_axis_labels_use_the_listing_currency()
pub fn r_test_chart_axis_labels_use_the_listing_currency() -> pyo3::PyResult<()> { todo!("port tests/test_report_producer_handoff.py::test_chart_axis_labels_use_the_listing_currency") }

