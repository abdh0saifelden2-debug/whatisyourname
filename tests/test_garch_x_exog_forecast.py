"""GARCH-X can finally forecast: future exogenous values must be supplied (M7c).

Research + comparison: `plans/m7c-garch-x-exog-forecast-plan.md`. Donor: `bashtage/arch` 8.0.0
`ARX.forecast(..., *, x=None)`.

## The defect

`ARX(y, x=X).fit().forecast(horizon=h)` **requires** `x=`, and arch says so:

    TypeError: x is None but the model contains exogenous variables.
    You must provide expected values to use for the exogenous variables to construct forecasts.

Our GARCH-X block never passed it, so the branch raised every single time, fell through to plain
GARCH via the broad `except`, and `model_name="garch_x"` was **never returned in production**.
M7 made the failure audible; this makes it work.

## The decision, and why it is settled rather than assumed

arch delegates the choice — it offers no hold-last default. Measured on a 300-point fixture:

    (a) no x             -> TypeError
    (b) x = last value   -> vol = [0.009896 0.009919 0.009919 0.009919 0.009919]
    (c) x = trailing mean-> vol = [0.009896 0.009919 0.009919 0.009919 0.009919]
    (d) last vs mean     -> 0.000% relative difference

So the policy is empirically immaterial here (the exogenous term enters the conditional MEAN;
the variance is driven by the GARCH recursion). **Hold-last** was chosen because it adds no
modelling assumption and matches the rest of the module.

## The shape trap I hit on the first attempt

arch accepts `(nforecast, horizon)` **only for a single exogenous variable**. With several it
requires a **3-d** array where `x[j]` is the j-th column. My first fix broadcast
`(1, n_features)`, which arch rejected with *"1- and 2-dimensional x values can only be used
when there is a single exogenous variable"* — and the M7 instrumentation reported that reason
rather than failing silently, which is how it was diagnosed in one step.
"""

from __future__ import annotations

import pathlib

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import fit_garch, fit_garch_midas

pytest.importorskip("arch")

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _data(n: int = 300, seed: int = 3):
    rng = np.random.default_rng(seed)
    ret = rng.normal(0, 0.01, n)
    cache = pd.DataFrame(
        {"ret": ret, "f1": rng.normal(0, 1, n), "f2": rng.normal(0, 1, n)},
        index=pd.date_range("2020-01-01", periods=n, freq="D"),
    )
    return ret, cache


# ---------------------------------------------------------------------------
# The defect: garch_x must be reachable
# ---------------------------------------------------------------------------


def test_garch_x_is_actually_reachable() -> None:
    """THE test. Before the fix this always returned `garch` with a garch_x_failed error."""
    ret, cache = _data()
    fc, met = fit_garch(ret, n_forecast=5, cache=cache, extra_variables=["f1", "f2"])
    assert met.model_name == "garch_x", (
        f"garch_x is still unreachable: model={met.model_name!r} error={str(met.error)[:120]!r}"
    )
    assert met.error is None, f"a successful GARCH-X fit reported an error: {met.error!r}"
    assert fc is not None and len(fc) == 5
    assert np.all(np.isfinite(fc))
    assert np.all(np.asarray(fc) > 0), "volatility forecasts must be positive"


def test_garch_x_forecast_is_on_the_volatility_scale() -> None:
    """A forecast of order 1e-3 against |r| ~ 8e-3 would mean a units error."""
    ret, cache = _data()
    fc, _ = fit_garch(ret, n_forecast=5, cache=cache, extra_variables=["f1", "f2"])
    ratio = float(np.mean(fc)) / float(np.abs(ret).mean())
    assert 0.3 < ratio < 3.0, f"GARCH-X forecast is off the realized scale: ratio {ratio:.3f}"


def test_single_exogenous_variable_uses_the_2d_form() -> None:
    """arch accepts 2-d only for ONE exog variable; that case must work too."""
    ret, cache = _data()
    fc, met = fit_garch(ret, n_forecast=5, cache=cache, extra_variables=["f1"])
    assert met.model_name == "garch_x", (
        f"the single-exog path failed: {met.model_name!r} error={str(met.error)[:120]!r}"
    )
    assert fc is not None and np.all(np.isfinite(fc))


def test_no_exog_still_uses_plain_garch() -> None:
    """Non-regression: without extra variables nothing changes."""
    ret, _ = _data()
    fc, met = fit_garch(ret, n_forecast=5)
    assert met.model_name == "garch"
    assert met.fitted is True
    assert np.all(np.isfinite(fc))


def test_garch_midas_is_unaffected() -> None:
    """`fit_garch_midas` builds its own ARX WITHOUT exog, so its forecast needs no `x=`.

    Asserted explicitly: adding `x=` there would be a new error (there is no exog to supply).
    """
    ret, cache = _data()
    macro = pd.DataFrame({"m1": np.random.default_rng(7).normal(0, 1, len(ret))}, index=cache.index)
    fc, met = fit_garch_midas(ret, macro_features=macro, n_forecast=3)
    assert met.fitted is True, f"GARCH-MIDAS broke: {met.error!r}"
    assert fc is not None and np.all(np.isfinite(fc))


# ---------------------------------------------------------------------------
# Both call sites must supply x= (the half-repair trap)
# ---------------------------------------------------------------------------


def test_both_forecast_calls_supply_future_exog() -> None:
    """The validation AND final forecast calls both need `x=`.

    This repo has paid twice for fixing one site and leaving its sibling (M14's two mask
    sites, M7's two alignment sites), so the count is asserted on code rather than trusted.
    """
    src = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    body = src[src.index("def fit_garch(") : src.index("\ndef fit_garch_midas(")]
    # Both arch forecasts inside the GARCH-X block must pass x=
    assert body.count("_future_x(") >= 2, (
        "fewer than two call sites pass future exog; one of the GARCH-X forecasts omits x="
    )
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("#"))
    # And no bare `forecast(horizon=...)` inside the X block may remain un-parameterised.
    assert "_fobj = _res_x.forecast(\n" not in code or "x=_future_x" in code


def test_hold_last_policy_is_logged() -> None:
    """The policy is a decision, so it must be visible rather than merely applied."""
    src = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    assert "hold-last policy" in src, "the future-exog policy is not logged"


def test_exog_shape_matches_the_donor_contract() -> None:
    """1 exog -> 2-d (1, horizon); N exog -> 3-d with N panels.

    Encoded because arch's error message was the only thing that revealed this, and it cost a
    cycle: "1- and 2-dimensional x values can only be used when there is a single exogenous
    variable".
    """
    src = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    assert "np.full((1, horizon), _last_row[0])" in src, "the single-exog 2-d form is missing"
    assert "np.repeat(_last_row.reshape(-1, 1, 1), horizon, axis=2)" in src, (
        "the multi-exog 3-d form is missing"
    )
