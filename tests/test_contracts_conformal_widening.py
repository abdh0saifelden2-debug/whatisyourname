"""R470: two-hundred-and-sixty-second contract -- `operator1.models.conformal.
build_conformal_result` and `conformal_prediction_intervals`.

Context: `conformal_prediction_intervals(predictions, calibrator, horizon_days)`
maps each variable to `calibrator.predict_interval(...)`; every calibrator's
`predict_interval` returns a **`ConformalInterval` dataclass** (never a dict).
`build_conformal_result(...)` builds a `ConformalResult` across variables and
horizons, then applies the documented **regime / event / geo widening** and the
**width cap**.

**DEFECT FOUND AND FIXED (R470):** the widening block guarded on
`isinstance(interval, dict)`, so on the dataclass path it never ran -- the
documented regime/event/geo widening was dead code for every interval the system
actually produces. The fix handles both shapes the way the width-cap block
already did, and the cap block now also keeps `interval_width` in step with the
capped bounds (it previously described the pre-cap width).

Measured and pinned (calibrator coverage 0.9, adaptive False, 20 residuals
0.05..1.0 so the quantile is 1.0 -> a bare 1d interval of 99.0-101.0):

* a bare `build_conformal_result` (no widening args) -> **99.0 / 101.0**, width
  2.0, and **no** `total_widen_factor` / `width_capped`;
* `regime_transition_prob=0.35, regime_vol_ratio=2.0` -> the widen factor is
  **1.125** (blend = (0.35-0.3)/0.4), the interval **98.875 / 101.125**, width
  **2.25**, `regime_widened` True -- the widening now reaches the interval;
* a large interval (residuals 1..20 -> h1 width 40 vs the 0.25 cap) -> capped to
  **87.5 / 112.5**, `interval_width` **25.0** and `width_capped` True (both were
  stale/absent before the fix);
* the h5 cap (0.35) -> **82.5 / 117.5**, width 35.0, capped;
* the three `predict_interval` methods all annotate `-> ConformalInterval`.

**Discriminating cases:** the widen factor 1.125 and its bounds (a dict-only
guard leaves the interval at 99.0/101.0), and the capped `interval_width` 25.0
(it was 40.0 before).

NOT pinned here: the other conformal calibrators.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.models.conformal import (
    MIN_CALIBRATION_SAMPLES,
    ConformalCalibrator,
    build_conformal_result,
    conformal_prediction_intervals,
)


def _small_calibrator() -> ConformalCalibrator:
    c = ConformalCalibrator(coverage=0.9, adaptive=False)
    for i in range(MIN_CALIBRATION_SAMPLES):
        c.add_residual(float(i + 1) * 0.05, "revenue")
    return c


def _big_calibrator() -> ConformalCalibrator:
    c = ConformalCalibrator(coverage=0.9, adaptive=False)
    for i in range(MIN_CALIBRATION_SAMPLES):
        c.add_residual(float(i + 1), "revenue")
    return c


_CAL = _small_calibrator()
_BIG = _big_calibrator()
_FORECASTS = {"revenue": {"1d": 100.0}}
_FORECASTS_5D = {"revenue": {"5d": 100.0}}

_RESULT_CONTRACT = Contract(
    name="build_conformal_result",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, args),
    cases=(
        (_CAL, _FORECASTS, {"1d": 1}),
        (_CAL, _FORECASTS, {"1d": 1}, 0.35, 2.0),
        (_BIG, _FORECASTS, {"1d": 1}),
        (_BIG, _FORECASTS_5D, {"5d": 5}),
    ),
)


def _matches(result, args) -> bool:
    iv = result.intervals["revenue"]
    (h_label, interval) = next(iter(iv.items()))
    if args[0] is _CAL:
        if len(args) > 3:  # the widened case
            return (
                abs(interval.lower - 98.875) < 1e-9
                and abs(interval.upper - 101.125) < 1e-9
                and abs(interval.interval_width - 2.25) < 1e-9
                and abs(interval.total_widen_factor - 1.125) < 1e-9
                and interval.regime_widened is True
            )
        return (
            abs(interval.lower - 99.0) < 1e-9
            and abs(interval.upper - 101.0) < 1e-9
            and abs(interval.interval_width - 2.0) < 1e-9
            and not hasattr(interval, "total_widen_factor")
        )
    if h_label == "5d":
        return (
            abs(interval.lower - 82.5) < 1e-9
            and abs(interval.upper - 117.5) < 1e-9
            and abs(interval.interval_width - 35.0) < 1e-9
            and getattr(interval, "width_capped", False) is True
        )
    return (
        abs(interval.lower - 87.5) < 1e-9
        and abs(interval.upper - 112.5) < 1e-9
        and abs(interval.interval_width - 25.0) < 1e-9
        and getattr(interval, "width_capped", False) is True
    )


def test_the_result_contract_holds():
    assert _RESULT_CONTRACT.check(build_conformal_result) == 4


def test_the_bare_interval_is_untouched():
    res = build_conformal_result(_CAL, _FORECASTS, {"1d": 1})
    iv = res.intervals["revenue"]["1d"]
    assert abs(iv.lower - 99.0) < 1e-9 and abs(iv.upper - 101.0) < 1e-9
    assert abs(iv.interval_width - 2.0) < 1e-9
    assert not hasattr(iv, "total_widen_factor")


def test_the_regime_widening_reaches_the_dataclass():
    res = build_conformal_result(
        _CAL, _FORECASTS, {"1d": 1}, regime_transition_prob=0.35, regime_vol_ratio=2.0
    )
    iv = res.intervals["revenue"]["1d"]
    assert abs(iv.total_widen_factor - 1.125) < 1e-9
    assert abs(iv.lower - 98.875) < 1e-9 and abs(iv.upper - 101.125) < 1e-9
    assert abs(iv.interval_width - 2.25) < 1e-9
    assert iv.regime_widened is True


def test_the_width_cap_keeps_interval_width_in_step():
    res = build_conformal_result(_BIG, _FORECASTS, {"1d": 1})
    iv = res.intervals["revenue"]["1d"]
    assert abs(iv.lower - 87.5) < 1e-9 and abs(iv.upper - 112.5) < 1e-9
    assert abs(iv.interval_width - 25.0) < 1e-9
    assert getattr(iv, "width_capped", False) is True
    res5 = build_conformal_result(_BIG, _FORECASTS_5D, {"5d": 5})
    iv5 = res5.intervals["revenue"]["5d"]
    assert abs(iv5.lower - 82.5) < 1e-9 and abs(iv5.upper - 117.5) < 1e-9
    assert abs(iv5.interval_width - 35.0) < 1e-9


def test_the_prediction_intervals_wrapper():
    ivs = conformal_prediction_intervals({"revenue": 100.0}, _CAL, 1)
    assert list(ivs) == ["revenue"]
    assert abs(ivs["revenue"].lower - 99.0) < 1e-9


def test_the_contract_refuses_the_dict_only_guard_mutation():
    def dict_only_guard(
        calibrator,
        forecasts,
        horizons,
        regime_transition_prob=None,
        regime_vol_ratio=None,
        event_uncertainty_premium=None,
        geo_concentration_hhi=None,
    ):
        """Bad: the pre-fix guard -- widening only fires for dict-shaped intervals."""
        result = build_conformal_result(
            calibrator,
            forecasts,
            horizons,
            regime_transition_prob,
            regime_vol_ratio,
            event_uncertainty_premium,
            geo_concentration_hhi,
        )
        # restore the old behaviour: undo the widening on the dataclass
        for h_dict in result.intervals.values():
            for iv in h_dict.values():
                if getattr(iv, "regime_widened", False):
                    iv.lower = 99.0
                    iv.upper = 101.0
        return result

    got = dict_only_guard(
        _CAL, _FORECASTS, {"1d": 1}, regime_transition_prob=0.35, regime_vol_ratio=2.0
    )
    iv = got.intervals["revenue"]["1d"]
    assert abs(iv.lower - 99.0) < 1e-9  # the old (unwidened) bound
    try:
        _RESULT_CONTRACT.check(dict_only_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the dead dict-only widening.
        pass
    else:
        raise AssertionError("the clause accepted the dead dict-only widening")


def test_the_contract_refuses_the_stale_width_mutation():
    def stale_width(calibrator, forecasts, horizons, *args, **kwargs):
        """Bad: the cap moves the bounds but leaves interval_width at the pre-cap value."""
        result = build_conformal_result(calibrator, forecasts, horizons, *args, **kwargs)
        for h_dict in result.intervals.values():
            for iv in h_dict.values():
                if getattr(iv, "width_capped", False):
                    iv.interval_width = 40.0
        return result

    got = stale_width(_BIG, _FORECASTS, {"1d": 1})
    iv = got.intervals["revenue"]["1d"]
    assert abs(iv.interval_width - 40.0) < 1e-9
    try:
        _RESULT_CONTRACT.check(stale_width)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the stale width field.
        pass
    else:
        raise AssertionError("the clause accepted the stale width field")
