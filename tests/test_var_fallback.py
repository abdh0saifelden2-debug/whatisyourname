"""VAR must say when it substituted AR(1) (M8).

Research + comparison: `plans/m8-var-fallback-plan.md`. Donors: `statsmodels`
`tsa/vector_ar` (via `statsmodels.tsa.api.VAR`) and `tsa/ar_model.AutoReg`.

## The defect

`fit_var` falls back to a univariate AR(1) on any failure. That is a reasonable
engineering choice -- measured, on a target deliberately driven by another column, AR(1)
was only **1.02x** worse (rmse 0.617461 vs 0.607030), so the substitution does not cost
much accuracy. What was wrong is that **nothing said it happened**:

    model_name = 'ar1'      <- the only signal
    fitted     = True
    error      = None       <- no reason recorded
    forecasts  = [-0.0087  0.0444  0.0399]

The VAR's failure reason was assigned to `parent_metrics`, an object the caller never
receives, and then a fresh `ModelMetrics` was returned. The cascade sets
`model_failed_var=True` only when `fcast is None`, which a successful fallback prevents --
so from its point of view a working VAR had been fitted.

This is the same "reports the wrong good news" pattern as the silent GARCH-X fallback
(M7), and the same class as F09/F24: a mechanism that is real but not observable.

## A claim I retracted at the comparison step

I expected AR(1) to be materially worse. Measured 1.02x. The plan records that, so the
docstring here does not overstate what the fallback costs.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import _MIN_OBS_VAR, fit_var

pytest.importorskip("statsmodels")


def _frame(n: int = 300, seed: int = 5) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    base = rng.normal(0, 1, n)
    return pd.DataFrame(
        {
            "close": 100 + np.cumsum(rng.normal(0, 0.5, n)),
            "v1": base,
            "v2": np.roll(base, 1) + rng.normal(0, 0.1, n),
            "v3": rng.normal(0, 1, n),
        },
        index=pd.date_range("2023-01-01", periods=n, freq="D"),
    )


# ---------------------------------------------------------------------------
# The transparency contract
# ---------------------------------------------------------------------------


def test_forced_failure_names_the_fallback_and_keeps_the_reason() -> None:
    """A VAR failure must be visible on the record the caller actually receives.

    Duplicate columns make the design singular (measured: "2-th leading minor of the
    array is not positive definite").
    """
    rng = np.random.default_rng(4)
    same = rng.normal(0, 1, 150)
    df = pd.DataFrame(
        {"a": same, "b": same},
        index=pd.date_range("2023-01-01", periods=150, freq="D"),
    )
    fc, met = fit_var(df, "a", n_forecast=3)

    assert fc is not None, "the fallback produced no forecast at all"
    assert np.all(np.isfinite(fc))
    assert met.model_name == "ar1_fallback", (
        f"the fallback did not identify itself: model_name={met.model_name!r}"
    )
    assert met.fitted is True
    # The reason must survive onto the returned record.
    assert met.error, "the VAR failure reason was lost"
    assert "ar1" in met.error.lower()
    assert "positive definite" in met.error or "Insufficient" in met.error, (
        f"the reason does not describe the actual failure: {met.error!r}"
    )


def test_insufficient_observations_route_also_reports_the_reason() -> None:
    """The second fallback entry point has the same contract."""
    rng = np.random.default_rng(4)
    n = _MIN_OBS_VAR - 1
    df = pd.DataFrame(
        {"a": rng.normal(0, 1, n), "b": rng.normal(0, 1, n)},
        index=pd.date_range("2023-01-01", periods=n, freq="D"),
    )
    fc, met = fit_var(df, "a", n_forecast=3)
    assert fc is not None
    assert met.model_name == "ar1_fallback"
    assert met.error and "Insufficient observations" in met.error


def test_clean_var_still_reports_its_own_name_without_an_error() -> None:
    """Non-regression: a successful VAR must not gain a spurious error string."""
    df = _frame()
    fc, met = fit_var(df, "close", n_forecast=3)
    assert fc is not None
    assert met.fitted is True
    assert met.model_name.startswith("var(lag="), (
        f"a successful VAR changed its name: {met.model_name!r}"
    )
    assert met.error is None, "a successful VAR carries an error string"


def test_the_two_paths_are_distinguishable_by_name_alone() -> None:
    """A consumer that only reads `model_name` must be able to tell them apart.

    That is the whole point: `fitted` is True on both paths, so the name and the error
    string are the only signals available.
    """
    rng = np.random.default_rng(4)
    same = rng.normal(0, 1, 150)
    bad = pd.DataFrame(
        {"a": same, "b": same}, index=pd.date_range("2023-01-01", periods=150, freq="D")
    )
    _, fallback = fit_var(bad, "a", n_forecast=1)

    _, good = fit_var(_frame(), "close", n_forecast=1)

    assert fallback.model_name != good.model_name
    assert fallback.fitted == good.fitted  # both True -- which is why the name matters


# ---------------------------------------------------------------------------
# The long-horizon dispatch set
# ---------------------------------------------------------------------------


def test_fallback_name_is_recognised_by_the_long_horizon_dispatch() -> None:
    """`_ar_models` must contain the new name, or the fallback silently drops out.

    The cascade dispatches a long-horizon tree model when the winning model is in
    `_ar_models`. Renaming `ar1` -> `ar1_fallback` without updating that set would have
    quietly excluded the fallback from that logic -- a refactor hazard the rename creates.
    """
    import pathlib

    src = (
        pathlib.Path(__file__).resolve().parent.parent / "operator1" / "models" / "forecasting.py"
    ).read_text(encoding="utf-8")
    start = src.index("_ar_models = {")
    block = src[start : src.index("}", start) + 1]
    assert '"ar1_fallback"' in block, "_ar_models does not list ar1_fallback"
    assert '"ar1",' in block, "the plain ar1 entry was removed instead of kept"


# ---------------------------------------------------------------------------
# Refit cap
# ---------------------------------------------------------------------------


def test_refit_cap_uses_the_full_data_length() -> None:
    """The refit must not be capped more tightly than the training fit.

    `lag_order` derives from `len(train)`; reusing it for the full-data refit capped the
    refit below what the available data allowed. Code-level assertion, since the selected
    lag is data-dependent and both fixtures happened to agree.
    """
    import pathlib

    src = (
        pathlib.Path(__file__).resolve().parent.parent / "operator1" / "models" / "forecasting.py"
    ).read_text(encoding="utf-8")
    start = src.index("def fit_var(")
    body = src[start : src.index("\ndef _fit_ar1_fallback(")]
    assert "maxlags=max(1, min(max_lag, len(clean) // 3))" in body, (
        "the full-data refit is capped from the training length again"
    )
