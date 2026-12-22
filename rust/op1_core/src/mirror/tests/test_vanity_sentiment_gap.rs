//! MIRROR of `tests/test_vanity_sentiment_gap.py`.
//! `_sentiment_reality_gap` must read the column the producer actually writes.
//! 
//! A column-name drift made one vanity dimension permanently dead.
//! 
//! `features/news_sentiment.py` writes ``sentiment_score``. This function read
//! ``news_sentiment_score`` -- a name **no module produces**. Grepped every writer in
//! the tree to confirm. With an all-NaN series, ``has_data`` was always False, so the
//! sub-score was always NaN, and because ``compute_vanity_score`` re-normalises by
//! the actual weight used (``composite / total_weight``), the 15% that
//! ``sentiment_gap`` carries was silently redistributed rather than reported as
//! missing.
//! 
//! Measured before the fix, on a fixture with clearly positive sentiment and clearly
//! declining financial health: **0** non-null outputs. After: **39**, maximum 56.95.
//! 
//! This is the same silent column-name-drift class as the translator and the buyback
//! fix in the same module -- ``_buyback_waste`` had the identical defect and was
//! repaired earlier by reading ``stock_buybacks`` first.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Positive sentiment against declining financial health -- a clear gap.
/// python: def _fixture()
pub fn r__fixture() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::_fixture") }

/// python: def test_it_reads_the_canonical_column()
pub fn r_test_it_reads_the_canonical_column() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_it_reads_the_canonical_column") }

/// Negative control: the old column name yields nothing.
/// python: def test_it_was_dead_before_the_fix()
pub fn r_test_it_was_dead_before_the_fix() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_it_was_dead_before_the_fix") }

/// A caller supplying the old name keeps working.
/// python: def test_legacy_alias_still_accepted()
pub fn r_test_legacy_alias_still_accepted() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_legacy_alias_still_accepted") }

/// Only positive sentiment counts; negative sentiment is not a vanity gap.
/// python: def test_positive_sentiment_is_required()
pub fn r_test_positive_sentiment_is_required() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_positive_sentiment_is_required") }

/// python: def test_missing_health_score_degrades_to_nan()
pub fn r_test_missing_health_score_degrades_to_nan() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_missing_health_score_degrades_to_nan") }

/// A gap needs a *decline*; flat health is not vanity.
/// python: def test_flat_health_scores_no_gap()
pub fn r_test_flat_health_scores_no_gap() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_flat_health_scores_no_gap") }

/// The dimension carries 15% weight, so it must appear in the composite.
/// python: def test_the_subscore_reaches_the_vanity_composite()
pub fn r_test_the_subscore_reaches_the_vanity_composite() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_the_subscore_reaches_the_vanity_composite") }

/// python: def test_the_score_is_bounded()
pub fn r_test_the_score_is_bounded() -> pyo3::PyResult<()> { todo!("port tests/test_vanity_sentiment_gap.py::test_the_score_is_bounded") }

