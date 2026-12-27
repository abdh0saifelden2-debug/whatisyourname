//! MIRROR of `tests/test_policy_risk_normalisation.py`.
//! The policy-risk score must not depend on the size of the keyword taxonomy.
//! 
//! The previous normalisation was:
//! 
//!     score = total_hits / (total_keywords * 0.05)
//! 
//! where `total_keywords` is the size of the whole `_POLICY_RISK_TAXONOMY` dict (60
//! when this was written, so 3 hits saturated the score). The consequence is
//! one-directional and invisible: editing **any** category -- adding one word to
//! "trade" -- moves the shared denominator and therefore **rescales every score**,
//! including scores for articles that mention none of the edited words. A relevance
//! score should not depend on how many words the dictionary happens to contain.
//! 
//! The fix pins the saturation point as a constant derived from the old effective
//! value (`60 x 0.05 = 3`), so **every current score is unchanged** -- this is a
//! pure refactor at default settings, verified below -- while the coupling is gone.
//! It is now tunable via `news_sentiment.policy_risk_saturate_at`, like the conflict
//! weights already are.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// The previous expression, reproduced exactly for comparison.
/// python: def _old_normalisation(text)
pub fn r__old_normalisation() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::_old_normalisation") }

/// No published number moves. This is the whole justification for the refactor.
/// python: def test_scores_are_identical_to_the_previous_expression(text)
pub fn r_test_scores_are_identical_to_the_previous_expression() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_scores_are_identical_to_the_previous_expression") }

/// The constant must be the old saturation point, not a fresh guess.
/// python: def test_the_constant_reproduces_the_old_effective_value()
pub fn r_test_the_constant_reproduces_the_old_effective_value() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_the_constant_reproduces_the_old_effective_value") }

/// Adding keywords must not move the score of an unrelated article.
/// python: def test_editing_the_taxonomy_no_longer_rescales_scores(monkeypatch)
pub fn r_test_editing_the_taxonomy_no_longer_rescales_scores() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_editing_the_taxonomy_no_longer_rescales_scores") }

/// Negative control: prove the coupling existed, so the fix is not vacuous.
/// python: def test_the_old_expression_would_have_moved(monkeypatch)
pub fn r_test_the_old_expression_would_have_moved() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_the_old_expression_would_have_moved") }

/// python: def test_known_articles_still_score_as_expected()
pub fn r_test_known_articles_still_score_as_expected() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_known_articles_still_score_as_expected") }

/// python: def test_the_score_is_bounded()
pub fn r_test_the_score_is_bounded() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_the_score_is_bounded") }

/// python: def test_the_dominant_category_is_reported()
pub fn r_test_the_dominant_category_is_reported() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_the_dominant_category_is_reported") }

/// The function feeds cached columns, so the refactor must not break wiring.
/// python: def test_it_reaches_the_cache_columns()
pub fn r_test_it_reaches_the_cache_columns() -> pyo3::PyResult<()> { todo!("port tests/test_policy_risk_normalisation.py::test_it_reaches_the_cache_columns") }

