"""Property tests for prediction-interval invariants.

These are **contract tests**: they assert properties that must hold for *every*
input, not snapshots of one run's numbers. That distinction matters here.

The bug these exist to catch is `abs_cap` in
``operator1/models/prediction_aggregator.py``, which clamped every interval to
``point ± 0.5 * |point|``. An example-based test could not see it: a width of
exactly half the point forecast looks entirely plausible in isolation. What
exposes it is a *scaling* property -- multiply the input by 10 and an honest
interval must scale with it, while the cap stays frozen.

The property set follows the standard checklist for scientific numerical code
(conservation / symmetry / scaling / monotonicity / bounds / null-behaviour):

* **Bounds**        ``lower <= point <= upper``
* **Ordering**      bounds stay finite and ordered after any transform
* **Scaling**       ``f(k * x) ~ k * f(x)`` for a homogeneous interval rule
* **Monotonicity**  a lower survival probability never narrows the interval
* **Null**          NaN/empty input yields NaN, never a confident value

Reference: MAPIE's interval metrics (RCS, RMWS, CWI) define the same
quantities -- coverage, mean width, and the width/coverage trade-off -- which is
why ``regression_coverage_score`` and friends in ``prediction_ledger`` can be
used to verify this module from the outside.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from operator1.models.prediction_aggregator import (
    compute_uncertainty_bands,
    run_prediction_aggregation,
)
from tests.test_phase6_prediction_aggregator import (
    _make_cache,
    _make_forecast_result,
    _make_mc_result,
)

# Horizons exercised by every property below.
_HORIZON_LABELS = ["1d", "5d", "21d", "63d", "252d"]


def _half_width(pred) -> float:
    return (pred.upper_ci - pred.lower_ci) / 2.0


def _preds(result, variable: str = "current_ratio"):
    return result.predictions.get(variable, {})


# ---------------------------------------------------------------------------
# Bounds: lower <= point <= upper
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("h_label", _HORIZON_LABELS)
def test_bounds_contain_point(h_label: str) -> None:
    """The point forecast must lie inside its own interval."""
    cache = _make_cache(100)
    fr = _make_forecast_result(["current_ratio"])
    result = run_prediction_aggregation(cache, fr, mc_result=_make_mc_result(),
                                        save_to_cache=False)
    pred = _preds(result).get(h_label)
    if pred is None:
        pytest.skip(f"no prediction for {h_label}")
    assert pred.lower_ci <= pred.point_forecast <= pred.upper_ci, (
        f"{h_label}: point {pred.point_forecast} outside "
        f"[{pred.lower_ci}, {pred.upper_ci}]"
    )


def test_bounds_finite_and_ordered_everywhere() -> None:
    """No NaN, no inverted interval, across every variable and horizon."""
    cache = _make_cache(120)
    fr = _make_forecast_result()
    result = run_prediction_aggregation(cache, fr, mc_result=_make_mc_result(),
                                        save_to_cache=False)

    checked = 0
    for var, horizons in result.predictions.items():
        for h_label, pred in horizons.items():
            if math.isnan(pred.point_forecast):
                continue
            assert math.isfinite(pred.lower_ci), f"{var}/{h_label}: lower is NaN"
            assert math.isfinite(pred.upper_ci), f"{var}/{h_label}: upper is NaN"
            assert pred.lower_ci <= pred.upper_ci, (
                f"{var}/{h_label}: inverted interval "
                f"[{pred.lower_ci}, {pred.upper_ci}]"
            )
            checked += 1
    assert checked > 0, "no predictions were produced"


# ---------------------------------------------------------------------------
# Scaling: the property that catches a point-relative cap
# ---------------------------------------------------------------------------


def test_width_cap_scales_with_variable_magnitude() -> None:
    """The cap must scale with the variable, not with the point forecast.

    Scaling note: the aggregation fixtures return *fixed* forecast values, so
    rescaling the cache does not rescale the point and the interval correctly
    stays put. The property is therefore tested where it actually lives -- the
    cap helper -- by holding the point fixed and varying the variable's scale.
    """
    from operator1.models.prediction_aggregator import _interval_width_cap

    point = 1.6  # deliberately small relative to its own band, like current_ratio

    small = pd.DataFrame({"current_ratio": 1.5 + np.random.randn(200) * 0.005})
    large = pd.DataFrame({"current_ratio": 150.0 + np.random.randn(200) * 0.5})

    cap_small, _ = _interval_width_cap(
        var_name="current_ratio", point=point, base_hw=0.10, cache=small,
    )
    cap_large, _ = _interval_width_cap(
        var_name="current_ratio", point=point, base_hw=10.0, cache=large,
    )

    assert cap_small is not None and cap_large is not None
    assert cap_large > cap_small * 10, (
        f"cap did not scale with the base interval "
        f"({cap_small:.6f} -> {cap_large:.6f})"
    )


def test_cap_does_not_bind_on_an_honest_interval() -> None:
    """A cap that binds on every ordinary interval is the `abs_cap` bug.

    For a ratio variable whose honest width exceeds its own level, any
    `c * |point|` ceiling binds always. The cap must leave a normal interval
    untouched.
    """
    from operator1.models.prediction_aggregator import _interval_width_cap

    # current_ratio ~1.6 with an honest half-width of 0.44 -- i.e. 27% of the
    # point, comfortably legal, yet larger than most point-relative ceilings.
    cap, kind = _interval_width_cap(
        var_name="current_ratio",
        point=1.628,
        base_hw=0.439,
        cache=pd.DataFrame({"current_ratio": 1.5 + np.random.randn(200) * 0.005}),
    )
    assert cap is not None, "cap unexpectedly disabled"
    assert cap > 0.439, (
        f"cap ({cap:.6f}, kind={kind}) binds on an honest base interval "
        f"(0.439) -- this is the abs_cap collapse returning"
    )


def test_width_is_not_a_constant_fraction_of_point() -> None:
    """`hw / |point|` must not be identical across unrelated series.

    The `abs_cap` bug made this ratio exactly 0.500000 for both
    `current_ratio` and `debt_to_equity_abs` -- variables with completely
    different natural scales.
    """
    cache = _make_cache(120)
    fr = _make_forecast_result()
    result = run_prediction_aggregation(cache, fr, mc_result=None,
                                        save_to_cache=False)

    ratios = {}
    for var in ("current_ratio", "debt_to_equity_abs"):
        pred = result.predictions.get(var, {}).get("252d")
        if pred is None or pred.point_forecast == 0:
            continue
        ratios[var] = _half_width(pred) / abs(pred.point_forecast)

    if len(ratios) < 2:
        pytest.skip("need two variables with predictions to compare ratios")

    values = list(ratios.values())
    assert not all(abs(v - 0.5) < 1e-9 for v in values), (
        f"every interval is exactly 50% of its point forecast: {ratios}. "
        "This is the abs_cap collapse."
    )


# ---------------------------------------------------------------------------
# Monotonicity: distress must widen, never narrow
# ---------------------------------------------------------------------------


def test_low_survival_widens_bands() -> None:
    """Lower Monte Carlo survival must produce a wider interval."""
    cache = _make_cache(100)
    fr = _make_forecast_result(["current_ratio"])

    no_mc = run_prediction_aggregation(cache, fr, mc_result=None,
                                       save_to_cache=False)
    with_mc = run_prediction_aggregation(cache, fr, mc_result=_make_mc_result(),
                                         save_to_cache=False)

    for h_label in _HORIZON_LABELS:
        a = _preds(no_mc).get(h_label)
        b = _preds(with_mc).get(h_label)
        if a is None or b is None:
            continue
        if not b.survival_adjusted:
            continue
        assert _half_width(b) > _half_width(a), (
            f"{h_label}: survival_adjusted=True but width did not increase "
            f"({_half_width(a):.6f} -> {_half_width(b):.6f})"
        )


def test_uncertainty_bands_widen_monotonically_with_survival_shortfall() -> None:
    """As survival probability falls, the interval must not get narrower."""
    widths = []
    for surv in (1.0, 0.8, 0.6, 0.4, 0.2):
        lo, hi = compute_uncertainty_bands(
            100.0, 0.05, 21, survival_probability=surv,
        )
        widths.append((hi - lo) / 2.0)

    for i in range(1, len(widths)):
        assert widths[i] >= widths[i - 1] - 1e-12, (
            f"width decreased as survival fell: {widths}"
        )
    assert widths[-1] > widths[0], "survival had no effect on width at all"


# ---------------------------------------------------------------------------
# Null behaviour: NaN in, NaN out -- never a confident value
# ---------------------------------------------------------------------------


def test_nan_point_forecast_yields_nan_bounds() -> None:
    lo, hi = compute_uncertainty_bands(float("nan"), 0.05, 21)
    assert math.isnan(lo) and math.isnan(hi)


def test_zero_rmse_still_produces_ordered_bounds() -> None:
    """A degenerate RMSE must not produce an inverted or NaN interval."""
    lo, hi = compute_uncertainty_bands(50.0, 0.0, 5)
    assert not math.isnan(lo) and not math.isnan(hi)
    assert lo <= 50.0 <= hi


def test_negative_point_forecast_keeps_ordering() -> None:
    """Variables can legitimately be negative (spreads, growth rates)."""
    lo, hi = compute_uncertainty_bands(-3.5, 0.4, 21)
    assert lo <= -3.5 <= hi
    assert (hi - lo) > 0


# ---------------------------------------------------------------------------
# Cross-check against the stored interval provenance
# ---------------------------------------------------------------------------


def test_interval_source_records_survival_and_caps() -> None:
    """`interval_source` must be auditable: a clamped interval says so."""
    cache = _make_cache(100)
    fr = _make_forecast_result(["current_ratio"])
    result = run_prediction_aggregation(cache, fr, mc_result=_make_mc_result(),
                                        save_to_cache=False)

    sources = {
        pred.interval_source
        for horizons in result.predictions.values()
        for pred in horizons.values()
    }
    assert sources, "no interval_source recorded"
    assert all(isinstance(s, str) and s for s in sources), sources
    # The base rule is always present.
    assert any(s.startswith(("rmse", "conformal")) for s in sources), sources
