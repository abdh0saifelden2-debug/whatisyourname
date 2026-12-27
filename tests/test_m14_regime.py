"""M14: regime detection must not be silently disabled by one missing optional column.

Research + comparison: `plans/m14-regime-detector-plan.md`. Donors: `hmmlearn` 0.3.3
(`GaussianHMM`) and `ruptures` (PELT).

## The defect (measured before the fix)

```
WITH volatility_21d     ->  hmm fitted=True   distinct regime_hmm=2
WITHOUT volatility_21d  ->  hmm fitted=False  distinct regime_hmm=0
        error='Insufficient observations for HMM (0 < 60) -- skipping'
```

400 rows, 400 valid returns, 0 usable rows reported. Cause: a missing optional column became
`np.full(n, nan)`, and the conjunction mask `~isnan(X).any(axis=1)` then eliminated every row.
`hmmlearn` genuinely rejects NaN (measured: `ValueError: Input contains NaN`), so dropping rows
is right — dropping ALL of them and then blaming the data is not.

## A second defect exposed by fixing the first

The orchestrator recomputed `valid_ret & ~isnan(volatility)` in TWO places to align the HMM
output. On the returns-only path that mask is empty, so a *successful* degraded fit failed to
align ("HMM output length mismatch (400 vs 0 valid)") and raised IndexError. Fixing only the
first site left the second live — recorded because that is exactly how a partial repair
masks itself.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.models.regime_detector import detect_regimes_and_breaks


def _planted(n: int = 400, seed: int = 2) -> tuple[pd.Series, pd.DatetimeIndex]:
    """Two regimes by construction: 10x volatility step at the midpoint."""
    rng = np.random.default_rng(seed)
    ret = np.concatenate([rng.normal(0, 0.005, n // 2), rng.normal(0, 0.05, n // 2)])
    return pd.Series(ret), pd.date_range("2020-01-01", periods=n, freq="D")


def _cache(ret: pd.Series, idx: pd.DatetimeIndex, with_vol: bool) -> pd.DataFrame:
    cols = {"return_1d": ret.values, "close": 100 + np.cumsum(ret.values)}
    if with_vol:
        cols["volatility_21d"] = ret.rolling(21).std().bfill().values
    return pd.DataFrame(cols, index=idx)


# ---------------------------------------------------------------------------
# The defect: the HMM must survive an absent optional volatility column
# ---------------------------------------------------------------------------


def test_hmm_fits_without_the_optional_volatility_column() -> None:
    """THE defect. Before the fix: fitted=False, 0 regimes, "insufficient observations".

    A planted 10x volatility step is unambiguous; with the column absent the detector used to
    produce nothing at all.
    """
    ret, idx = _planted()
    timeline, detector = detect_regimes_and_breaks(
        _cache(ret, idx, with_vol=False), n_regimes=2, random_state=2
    )
    assert detector.result.hmm_fitted is True, (
        f"HMM was disabled without volatility_21d: {detector.result.hmm_error!r}"
    )
    assert timeline["regime_hmm"].nunique(dropna=True) >= 2, (
        "a planted 10x vol swing produced fewer than 2 regimes without the optional column"
    )
    assert detector.result.hmm_error is None, "a successful fit reported an error"


def test_hmm_still_uses_volatility_when_present() -> None:
    """Non-regression: with the column present the behaviour must not change."""
    ret, idx = _planted()
    timeline, detector = detect_regimes_and_breaks(
        _cache(ret, idx, with_vol=True), n_regimes=2, random_state=2
    )
    assert detector.result.hmm_fitted is True
    assert timeline["regime_hmm"].nunique(dropna=True) >= 2


def test_regime_labels_are_assigned_on_both_paths() -> None:
    """The alignment bug: a successful degraded fit must still map labels onto the cache.

    Before the fix the orchestrator recomputed the 2-feature mask, which is empty on the
    returns-only path, so `regime_label` came out empty and downstream raised IndexError.
    """
    ret, idx = _planted()
    for with_vol in (True, False):
        timeline, _ = detect_regimes_and_breaks(
            _cache(ret, idx, with_vol=with_vol), n_regimes=2, random_state=2
        )
        assert "regime_label" in timeline.columns
        assert timeline["regime_label"].notna().any(), (
            f"no regime_label assigned with with_vol={with_vol}"
        )


# ---------------------------------------------------------------------------
# A genuine shortage must still refuse, and say WHY
# ---------------------------------------------------------------------------


def test_genuine_shortage_refuses_and_names_the_cause() -> None:
    """Too few returns is a real refusal -- and the message must name the input that was short.

    The old message said "Insufficient observations for HMM (0 < 60)" regardless of whether
    the shortage was the data or a missing feature column, which misdirects the operator.
    """
    rng = np.random.default_rng(0)
    tiny = pd.Series(rng.normal(0, 0.01, 30))
    idx = pd.date_range("2020-01-01", periods=30, freq="D")
    _timeline, detector = detect_regimes_and_breaks(
        pd.DataFrame({"return_1d": tiny.values, "close": 100 + np.cumsum(tiny.values)}, index=idx),
        n_regimes=2,
        random_state=2,
    )
    assert detector.result.hmm_fitted is False, "a 30-row cache should not fit an HMM"
    err = str(detector.result.hmm_error or "")
    assert "Insufficient observations" in err
    # The message now names the actual inputs, not just a bare count.
    assert "usable returns" in err, f"the message does not name the short input: {err!r}"
