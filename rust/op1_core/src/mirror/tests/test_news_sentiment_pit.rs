//! MIRROR of `tests/test_news_sentiment_pit.py`.
//! News sentiment must never propagate articles from outside the cache window.
//! 
//! The defect: when the articles lie outside the cache, `ffill` produced all-NaN and
//! the code fell back to `bfill`. That fills every *earlier* day with a *later*
//! article's score — placing a value on a day derived from news that had not been
//! published yet.
//! 
//! Measured before the fix, through the real entry point: a Jan–Feb 2023 cache and
//! one article dated 2026-12-10 gave `sentiment_score` = 0.3818 on **all 40 days**,
//! with `is_missing_sentiment` = 0, i.e. the cache claimed it had sentiment data
//! when the only evidence came from three years later.
//! 
//! Why this matters beyond backtests: GNews returns articles from "now", so any run
//! whose cache window ends before the fetch date received a fabricated constant
//! series. The comment in the original code justified the `bfill` as a fallback for
//! exactly that case, which is how a look-ahead came to be written down as a fix.
//! 
//! `reference_date` was added so an undated article can be anchored to the date being
//! analysed instead of to the wall clock. It is keyword-only with a `None` default,
//! so all existing callers keep working; the two production call sites
//! (`main.py`, `backtest_runner.py`) now pass it.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _cache(days)
pub fn r__cache() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::_cache") }

/// python: def _run(news, reference_date)
pub fn r__run() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::_run") }

/// The reproduction. Before the fix this filled all 40 days with one value.
/// python: def test_future_articles_are_not_smeared_backwards()
pub fn r_test_future_articles_are_not_smeared_backwards() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_future_articles_are_not_smeared_backwards") }

/// The specific shape of the bug: one value repeated across every day.
/// python: def test_future_articles_produce_no_single_constant_value()
pub fn r_test_future_articles_produce_no_single_constant_value() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_future_articles_produce_no_single_constant_value") }

/// No publication date: the score lands on the analysed date, not today.
/// python: def test_reference_date_anchors_undated_articles_inside_the_window()
pub fn r_test_reference_date_anchors_undated_articles_inside_the_window() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_reference_date_anchors_undated_articles_inside_the_window") }

/// The old fallback stamped today() on everything, manufacturing a series.
/// python: def test_undated_articles_without_a_reference_are_dropped_not_stamped()
pub fn r_test_undated_articles_without_a_reference_are_dropped_not_stamped() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_undated_articles_without_a_reference_are_dropped_not_stamped") }

/// Backward compatibility: every existing caller omits it.
/// python: def test_reference_date_is_optional()
pub fn r_test_reference_date_is_optional() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_reference_date_is_optional") }

/// python: def test_articles_inside_the_window_still_score()
pub fn r_test_articles_inside_the_window_still_score() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_articles_inside_the_window_still_score") }

/// The same defect existed in the policy-risk path and is guarded too.
/// python: def test_policy_risk_columns_also_have_no_look_ahead()
pub fn r_test_policy_risk_columns_also_have_no_look_ahead() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_policy_risk_columns_also_have_no_look_ahead") }

/// Guard the class of defect, not just the one path.
/// python: def test_no_bfill_anywhere_in_the_module()
pub fn r_test_no_bfill_anywhere_in_the_module() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_no_bfill_anywhere_in_the_module") }

/// `is_missing_sentiment` exists so "no news" is not read as "neutral news".
/// python: def test_missing_flag_distinguishes_absent_from_neutral()
pub fn r_test_missing_flag_distinguishes_absent_from_neutral() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_missing_flag_distinguishes_absent_from_neutral") }

/// python: def test_tiny_caches_do_not_crash(days)
pub fn r_test_tiny_caches_do_not_crash() -> pyo3::PyResult<()> { todo!("port tests/test_news_sentiment_pit.py::test_tiny_caches_do_not_crash") }

