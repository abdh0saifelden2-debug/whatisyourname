//! MIRROR of `tests/test_live_run_regressions.py`.
//! Regressions found by running the pipeline on real Kaggle hardware.
//! 
//! Both of these were invisible to the unit suite and to a local run; they only
//! appeared when the full pipeline executed on Kaggle with a real cache. Each test
//! below reproduces the exact failure that was observed there.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The type that caused 'TypeError: must be real number, not dict'.
/// python: def test_survival_probability_is_a_dict_but_must_be_logged_by_volume()
pub fn r_test_survival_probability_is_a_dict_but_must_be_logged_by_volume() -> pyo3::PyResult<()> { todo!("port tests/test_live_run_regressions.py::test_survival_probability_is_a_dict_but_must_be_logged_by_volume") }

/// The runner must not hand a dict to a numeric format spec.
/// python: def test_multi_frequency_runner_formats_dict_survival_safely()
pub fn r_test_multi_frequency_runner_formats_dict_survival_safely() -> pyo3::PyResult<()> { todo!("port tests/test_live_run_regressions.py::test_multi_frequency_runner_formats_dict_survival_safely") }

/// A premium-only failure must not cost the basic report.
/// python: def test_one_failing_report_tier_does_not_lose_the_others(monkeypatch)
pub fn r_test_one_failing_report_tier_does_not_lose_the_others() -> pyo3::PyResult<()> { todo!("port tests/test_live_run_regressions.py::test_one_failing_report_tier_does_not_lose_the_others") }

/// Documents the mechanism, so the workarounds are not cargo-culted.
/// python: def test_dict_survival_probability_breaks_numeric_formatting()
pub fn r_test_dict_survival_probability_breaks_numeric_formatting() -> pyo3::PyResult<()> { todo!("port tests/test_live_run_regressions.py::test_dict_survival_probability_breaks_numeric_formatting") }

/// A live run warned: "Section 'pid_controller' is missing 'available' flag".
/// python: def test_pid_section_carries_the_available_flag_the_schema_requires()
pub fn r_test_pid_section_carries_the_available_flag_the_schema_requires() -> pyo3::PyResult<()> { todo!("port tests/test_live_run_regressions.py::test_pid_section_carries_the_available_flag_the_schema_requires") }

/// The schema's requirement is met by every section it checks.
/// python: def test_all_optional_profile_sections_expose_available()
pub fn r_test_all_optional_profile_sections_expose_available() -> pyo3::PyResult<()> { todo!("port tests/test_live_run_regressions.py::test_all_optional_profile_sections_expose_available") }

/// A bar missing high/low/close must not be drawn as a candle.
/// python: def test_candlestick_completeness_requires_all_four_prices()
pub fn r_test_candlestick_completeness_requires_all_four_prices() -> pyo3::PyResult<()> { todo!("port tests/test_live_run_regressions.py::test_candlestick_completeness_requires_all_four_prices") }

