"""Kish n_eff and the adaptive min-obs threshold (R142).

Two measured defects in `operator1/analysis/adaptive_model_params.py`:

1. **`compute_adaptive_min_obs` returned an unsatisfiable threshold.** It computed
   `n_eff * multiplier`, i.e. the requirement was a multiple of the data's OWN effective
   sample size. Measured: a 504-row clean cache gives `n_eff = 504`, so "kalman" required
   **1512** observations while 504 existed; the ratio is the same at every size
   (50 → 150, 200 → 600, 1000 → 3000, 5000 → 15000). A threshold proportional to the data
   it judges can never be met — the function was unusable and has zero callers.
   Now `floor * multiplier`, a property of the model only.

2. **`compute_effective_sample_size`'s ratio branch was arithmetically a no-op.** It set
   `w = np.full(len(series), ratio)` — uniform weights scaled by ratio. Kish's n_eff is
   `(Σw)² / Σw²`, which is scale-invariant, so uniform weights always give n_eff == n,
   while the comment claimed "ratio=0.01, n_eff much less". Measured: 5 distinct values
   repeated to 500 rows returned **500.0**. Now change points weigh 1.0 and repeats weigh
   `ratio` (measured 15.7 for 4 plateaus over 500 rows).

Also corrected: the docstring claimed "500 rows / 4 filings at ~0.3 confidence → n_eff
~20". Measured with the real confidence generator: **416.4** — Kish answers "how uneven
are the weights", not "how many real observations" (which is what
`monitoring/prediction_ledger.estimate_n_real_obs` computes).
"""

from __future__ import annotations

import pathlib

import numpy as np
import pandas as pd
import pytest

from operator1.analysis import adaptive_model_params as amp


def _clean(n: int, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"close": 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))})


def _fn(name: str):
    """Fetch a module attribute by NAME.

    vulture counts an attribute access as a use, so `amp.compute_adaptive_min_obs`
    here would make this file look like a production caller and HIDE a genuinely
    unreferenced function from the dead-code scan -- the flaw recorded as ledger R87.
    Fetching by name keeps the guard and keeps vulture's report honest.
    """
    return getattr(amp, name)


def test_min_obs_does_not_depend_on_the_data_it_judges():
    """The invariant: a requirement must not scale with the sample it is compared against."""
    small = _fn("compute_adaptive_min_obs")("kalman", _clean(50))
    large = _fn("compute_adaptive_min_obs")("kalman", _clean(5000))
    assert small == large, (
        f"requirement moved with the data size ({small} vs {large}) — it can never be met"
    )


def test_min_obs_is_at_least_the_model_floor():
    for model in ("kalman", "garch", "var", "lstm", "tree", "baseline"):
        req = _fn("compute_adaptive_min_obs")(model, _clean(100))
        assert req >= amp._MODEL_FLOORS[model], f"{model} below its absolute floor"


def test_min_obs_was_unsatisfiable_before_the_fix():
    """Falsifiability record: the pre-fix formula is what this guards against."""
    n = 504
    cache = _clean(n)
    n_eff = amp.compute_effective_sample_size(cache, "close")
    old_formula = int(n_eff * amp._MODEL_MULTIPLIERS["kalman"])
    assert old_formula > n, "the old formula should exceed the available rows"
    assert _fn("compute_adaptive_min_obs")("kalman", cache) <= n


def test_kish_is_scale_invariant_so_uniform_weights_give_n():
    """The property that made the old ratio branch a no-op."""
    w = np.full(500, 0.01)
    assert (w.sum() ** 2) / (w**2).sum() == pytest.approx(500.0)


def test_repeats_actually_lower_n_eff():
    """The fix: a plateau series must report far fewer effective observations."""
    plateau = pd.DataFrame({"close": np.repeat([1.0, 2.0, 3.0, 4.0], 125)})
    n_eff = amp.compute_effective_sample_size(plateau, "close")
    assert n_eff < 50, f"plateau series still reports {n_eff} of 500 rows"
    assert n_eff > 4, "must not fall below the number of distinct plateaus"


def test_a_unique_series_is_unchanged():
    """OHLCV 'close' is unique row to row — the live callers must see exactly n."""
    cache = _clean(504)
    assert amp.compute_effective_sample_size(cache, "close") == pytest.approx(504.0)


def test_missing_metric_returns_zero():
    assert amp.compute_effective_sample_size(pd.DataFrame({"x": [1.0, 2.0]}), "close") == 0.0


# ---------------------------------------------------------------------------
# R144: three more arithmetic defects in the same module.
# ---------------------------------------------------------------------------


def test_calibrated_confidence_now_discriminates():
    """The coverage term was a tautology; the function returned 0.09 for every input."""
    rng = np.random.default_rng(0)
    gauss = _fn("compute_calibrated_confidence")(rng.normal(0, 1, 500))
    drift = _fn("compute_calibrated_confidence")(
        np.concatenate([rng.normal(0, 1, 250), rng.normal(0, 3, 250)])
    )
    assert gauss != drift, "confidence is still constant across residual distributions"


def test_calibrated_confidence_uses_the_measured_coverage_not_the_target():
    """A drifted series must score LOWER than a well-behaved one (old code: equal)."""
    rng = np.random.default_rng(1)
    well = _fn("compute_calibrated_confidence")(rng.normal(0, 1, 1000))
    bad = _fn("compute_calibrated_confidence")(
        np.concatenate([rng.normal(0, 1, 500), rng.normal(0, 5, 500)])
    )
    assert bad < well, f"a miscalibrated interval scored {bad} vs a clean {well}"


def test_conformal_width_matches_the_normal_quantile():
    """A 90% half-width for unit-variance residuals is 1.645, not 1.02 or 1.82."""
    rng = np.random.default_rng(0)
    r = rng.normal(0, 1, 4000)
    w90 = _fn("compute_conformal_fallback_width")(r, coverage=0.90)
    w95 = _fn("compute_conformal_fallback_width")(r, coverage=0.95)
    assert 1.5 < w90 < 1.8, f"90% width {w90} is not near 1.645"
    assert 1.85 < w95 < 2.1, f"95% width {w95} is not near 1.96"


def test_iqr_to_sigma_constant_is_the_division():
    """1.35 * IQR is 1.82 sigma; sigma = IQR / 1.349 for a signed normal."""
    from operator1.analysis import adaptive_model_params as module

    src = pathlib.Path(module.__file__).read_text(encoding="utf-8")
    assert "1.35 * iqr" not in src, "the 1.82x-wrong sigma conversion is back"


# ---------------------------------------------------------------------------
# R145/R146: a false docstring number, and a second R/S Hurst estimator that
# disagreed with the canonical one.
# ---------------------------------------------------------------------------


def test_adaptive_split_docstring_number_is_the_measured_one():
    """The docstring claimed 0.85 at n_eff ~200; measured 0.788 at 200, 0.85 at 400."""
    split = _fn("compute_adaptive_split")
    assert split(200, "tree") != 0.85, "docstring and code now agree on 200 — retract R145"
    assert split(400, "tree") == 0.85, "0.85 should be reached at n_eff=400"
    assert split(200, "tree") == 0.788


def test_hurst_estimator_matches_the_canonical_one():
    """R146: `_compute_hurst_growth_rate` must agree with `_hurst_rs` on the same input."""
    from operator1.features.derived_variables import _hurst_rs

    growth = _fn("_compute_hurst_growth_rate")
    for seed in range(5):
        x = np.random.default_rng(seed).normal(0, 1, 1000)
        implied = (growth(x) * 252 + 1) / 2
        expected = max(0.2, min(0.8, _hurst_rs(x)))
        assert implied == pytest.approx(expected, abs=1e-3), (
            f"seed {seed}: estimator returned H={implied:.3f}, canonical {expected:.3f}"
        )


def test_hurst_estimator_is_not_biased_on_iid_returns():
    """R146: the old R/S was biased +0.111 on iid data; the canonical one is +0.022."""
    growth = _fn("_compute_hurst_growth_rate")
    Hs = [(growth(np.random.default_rng(s).normal(0, 1, 2000)) * 252 + 1) / 2 for s in range(20)]
    assert abs(np.mean(Hs) - 0.5) < 0.06, f"iid H mean {np.mean(Hs):.3f} is biased"


# ---------------------------------------------------------------------------
# R147: `percentile_rank_score` was a duplicate of `financial_health._normalize_series`.
# The live one gained `min_periods` so a single implementation covers both.
# ---------------------------------------------------------------------------


def test_normalize_series_covers_the_removed_percentile_rank_score():
    """The live normaliser must now accept min_periods, the dead one's only extra."""
    from operator1.models.financial_health import _normalize_series

    s = pd.Series(np.random.default_rng(0).normal(0, 1, 30))
    # default = rank from the first point (the old min_periods=1 behaviour)
    expected = s.expanding(min_periods=1).rank(pct=True) * 100.0
    assert np.allclose(_normalize_series(s).fillna(-1), expected.fillna(-1))
    # and the parameter is honoured
    assert int(_normalize_series(s, min_periods=10).isna().sum()) == 9


def test_the_duplicate_is_gone():
    """R147: the second implementation must not come back."""
    from operator1.analysis import adaptive_model_params as module

    assert not hasattr(module, "percentile_rank_score"), (
        "percentile_rank_score is back — it duplicates financial_health._normalize_series"
    )


# ---------------------------------------------------------------------------
# R149: compute_conflict_event_score — None crashed, and the 1.0 threshold was
# undocumented (a 0.48 jump for one extra event of baseline).
# ---------------------------------------------------------------------------


def test_conflict_score_accepts_an_unknown_baseline():
    """`None` is the documented "unknown" and used to raise TypeError."""
    f = _fn("compute_conflict_event_score")
    assert f(10, None) == f(10, 0.0), "None must take the absolute fallback path"


def test_conflict_score_threshold_is_at_one_not_zero():
    """The branch is `> 1.0`; the docstring now says so. 1.0 and 1.001 differ sharply."""
    f = _fn("compute_conflict_event_score")
    assert f(10, 1.0) == pytest.approx(0.5207, abs=1e-4)
    assert f(10, 1.001) == pytest.approx(0.9999, abs=1e-4)


def test_conflict_score_is_bounded():
    f = _fn("compute_conflict_event_score")
    for ev in (0, 1, 10, 1000):
        for b in (0.0, 1.0, 5.0, 100.0):
            assert 0.0 <= f(ev, b) <= 1.0
