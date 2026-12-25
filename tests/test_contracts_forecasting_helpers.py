"""R392: hundred-and-sixty-first to hundred-and-sixty-fourth contracts -- the four pure
helpers at the top of `models/forecasting.py` that every model in the module reports
through: `_compute_metrics`, `_compute_residuals`, `_split_train_test` and
`_horizon_values`.

**161 -- `_compute_metrics`.** The docstring is one line and states both halves:
"Return (MAE, RMSE) for non-NaN aligned pairs." Measured and pinned: NaN pairs are
**dropped, not filled** -- `y_true=[1, 2, nan, 4]`, `y_pred=[1.5, 2, 3, 3]` over the
three surviving pairs gives MAE 0.5 and RMSE 0.645497; **all-NaN or empty input gives
`(nan, nan)`** rather than 0.0 (a metric that silently reads as perfect would win the
model comparison); and the two are the **mean of |residual|** and the **root of the mean
square**, in that order.

**The discriminating case is the order and the NaN policy.** A body returning
`(RMSE, MAE)` gives two plausible positive floats for a clean series but is refused
by the clause, and a body filling NaN with 0 gives a finite MAE where the real body
gives `nan` -- so a model whose predictions are entirely missing would compare as
*excellent* instead of unusable.

**162 -- `_compute_residuals`.** Docstring: "Return list of (actual - predicted)
residuals for non-NaN pairs... instead of synthetic +/-RMSE pairs." Measured and
pinned: the **sign is actual minus predicted** (not the reverse), NaN pairs are
dropped, an empty input gives `[]`, and **ragged inputs are truncated to the shorter
length** (the body compares `n = min(len(...))`).

**The discriminating case is the sign.** A body computing `predicted - actual` returns
a list of floats of exactly the right length and would flip the conformal calibration
interval's coverage; the clause pins the direction.

**163 -- `_split_train_test`.** Docstring: "Split a 1-D series into train/test (no
shuffle -- temporal)." Measured and pinned: the split is a **contiguous prefix**, the
default `test_frac=0.15` puts 8 of 10 points in train, the split point is
`max(1, int(n * (1 - test_frac)))` so a **single-point series goes entirely to
train** (`[1.0]`, `[]`), an empty series gives two empties, the two halves
concatenate back to the input, and **no value is dropped or duplicated**.

**The discriminating case is the no-shuffle clause.** A shuffling body returns two
arrays of the right sizes and the concatenation identity above is exactly what it
breaks -- it would train on the future and test on the past, the failure this module
spends its design on preventing.

**164 -- `_horizon_values`.** The docstring is unusually explicit: "forecasts
`max(HORIZONS)` steps once, so the per-horizon values are a slice of that one array.
This exists so the slicing rule lives in one place... Returns `{}` for a missing or
empty forecast, **never a dict of NaNs**." Measured and pinned: the labels are
`HORIZONS`' keys; the value for label `h` is `forecast[min(h - 1, len(forecast) - 1)]`
-- so a 300-step array gives `{1d: 1.0, 5d: 5.0, 21d: 21.0, 252d: 252.0}` and a
**2-step array clamps** to `{1d: 10.0, 5d: 20.0, 21d: 20.0, 252d: 20.0}` (the last
known step, not NaN and not an IndexError); `None` and an empty array give `{}`.

**The discriminating case is the empty/missing branch.** A body that sliced without
the length guard returns a dict of NaNs for a short forecast -- the "dict of NaNs" the
docstring explicitly forbids -- and is refused by the clause; a body that indexed
`forecast[h]` instead of `h - 1` returns floats of the right shape but off by one
step, which the clause's index equality refuses.

NOT pinned here: `HORIZONS` itself, `ModelMetrics`, `_load_tier_variables` and any
`fit_*` model.
"""

from __future__ import annotations

import math

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.models.forecasting import (
    HORIZONS,
    _compute_metrics,
    _compute_residuals,
    _horizon_values,
    _split_train_test,
)

_YT = np.array([1.0, 2.0, np.nan, 4.0])
_YP = np.array([1.5, 2.0, 3.0, 3.0])
_ALL_NAN = np.array([np.nan, np.nan])
_EMPTY = np.array([], dtype=float)
_LONG = np.arange(1.0, 300.0)
_SHORT = np.array([10.0, 20.0])


def _ensures_metrics(args, _kwargs, result) -> bool:
    y_true, y_pred = args
    mae, rmse = result
    if not isinstance(mae, float) or not isinstance(rmse, float):
        return False
    mask = ~(np.isnan(y_true) | np.isnan(y_pred))
    # THE RULE: with no surviving pair both metrics are NaN, never 0.0
    if mask.sum() == 0:
        return math.isnan(mae) and math.isnan(rmse)
    diff = y_true[mask] - y_pred[mask]
    # THE RULE: the pair is (MAE, RMSE) in that order, over the non-NaN pairs only
    return mae == float(np.mean(np.abs(diff))) and rmse == float(np.sqrt(np.mean(diff**2)))


_METRIC_CASES = (
    (_YT, _YP),
    (np.array([1.0, 2.0]), np.array([1.5, 2.0])),
    (_ALL_NAN, _ALL_NAN),
    (_EMPTY, _EMPTY),
)

METRICS_CONTRACT = Contract(
    name="_compute_metrics", requires=None, ensures=_ensures_metrics, cases=_METRIC_CASES
)


def _ensures_residuals(args, _kwargs, result) -> bool:
    y_true, y_pred = args
    if not isinstance(result, list):
        return False
    n = min(len(y_true), len(y_pred))
    mask = ~(np.isnan(y_true[:n]) | np.isnan(y_pred[:n]))
    # THE RULE: actual minus predicted, for the non-NaN aligned pairs of the shorter run
    expected = (y_true[:n][mask] - y_pred[:n][mask]).tolist()
    return result == expected


_RESIDUAL_CASES = (
    (_YT, _YP),
    (_EMPTY, _EMPTY),
    (np.array([1.0, 2.0, 3.0]), np.array([1.0, 1.0])),
    (_ALL_NAN, _ALL_NAN),
)

RESIDUALS_CONTRACT = Contract(
    name="_compute_residuals", requires=None, ensures=_ensures_residuals, cases=_RESIDUAL_CASES
)


def _ensures_split(args, _kwargs, result) -> bool:
    series = args[0]
    test_frac = args[1] if len(args) > 1 else 0.15
    train, test = result
    n = len(series)
    split = max(1, int(n * (1 - test_frac)))
    # THE RULE: a contiguous prefix, in order, nothing dropped or duplicated
    if list(train) != list(series[:split]) or list(test) != list(series[split:]):
        return False
    # THE RULE: the two halves concatenate back to the whole series (no shuffle)
    return list(train) + list(test) == list(series)


_SPLIT_CASES = (
    (np.arange(10.0),),
    (np.array([1.0]),),
    (_EMPTY,),
    (np.arange(10.0), 0.5),
)

SPLIT_CONTRACT = Contract(
    name="_split_train_test", requires=None, ensures=_ensures_split, cases=_SPLIT_CASES
)


def _ensures_horizon(args, _kwargs, result) -> bool:
    forecast = args[0]
    if not isinstance(result, dict):
        return False
    # THE RULE: a missing or empty forecast is {} and never a dict of NaNs
    if forecast is None or len(forecast) == 0:
        return result == {}
    # THE RULE: one entry per HORIZONS label, sliced at min(h - 1, len - 1)
    expected = {
        label: float(forecast[min(h - 1, len(forecast) - 1)]) for label, h in HORIZONS.items()
    }
    if result != expected:
        return False
    # THE RULE: every published value is a finite float (no NaN can leak in)
    return all(isinstance(v, float) and math.isfinite(v) for v in result.values())


_HORIZON_CASES = (
    (None,),
    (_EMPTY,),
    (_LONG,),
    (_SHORT,),
)

HORIZON_CONTRACT = Contract(
    name="_horizon_values", requires=None, ensures=_ensures_horizon, cases=_HORIZON_CASES
)


def test_the_metrics_contract_holds():
    assert METRICS_CONTRACT.check(_compute_metrics) == len(_METRIC_CASES)


def test_the_residuals_contract_holds():
    assert RESIDUALS_CONTRACT.check(_compute_residuals) == len(_RESIDUAL_CASES)


def test_the_split_contract_holds():
    assert SPLIT_CONTRACT.check(_split_train_test) == len(_SPLIT_CASES)


def test_the_horizon_contract_holds():
    assert HORIZON_CONTRACT.check(_horizon_values) == len(_HORIZON_CASES)


def test_nan_pairs_are_dropped_not_filled():
    """The discriminating rule for the metrics: a fully-missing prediction is useless."""
    mae, rmse = _compute_metrics(_YT, _YP)
    assert mae == 0.5
    assert abs(rmse - 0.6454972243679028) < 1e-12
    # a zero-fill would give a finite MAE over the NaN pair
    nan_mae, nan_rmse = _compute_metrics(_ALL_NAN, _ALL_NAN)
    assert math.isnan(nan_mae) and math.isnan(nan_rmse)
    empty_mae, empty_rmse = _compute_metrics(_EMPTY, _EMPTY)
    assert math.isnan(empty_mae) and math.isnan(empty_rmse)


def test_the_metrics_contract_refuses_a_swapped_pair():
    def swapped(y_true: np.ndarray, y_pred: np.ndarray):
        """The broken shape: (RMSE, MAE) -- two plausible positive floats, wrong order."""
        mask = ~(np.isnan(y_true) | np.isnan(y_pred))
        if mask.sum() == 0:
            return float("nan"), float("nan")
        diff = y_true[mask] - y_pred[mask]
        return float(np.sqrt(np.mean(diff**2))), float(np.mean(np.abs(diff)))

    got = swapped(np.array([1.0, 2.0]), np.array([1.5, 2.0]))
    assert got == (0.3535533905932738, 0.25), "clean series: RMSE first, MAE second"
    assert _compute_metrics(np.array([1.0, 2.0]), np.array([1.5, 2.0])) == (
        0.25,
        0.3535533905932738,
    )
    try:
        METRICS_CONTRACT.check(swapped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the swapped pair.
        pass
    else:
        raise AssertionError("the clause accepted (RMSE, MAE) for a (MAE, RMSE) contract")


def test_the_residual_sign_is_actual_minus_predicted():
    assert _compute_residuals(_YT, _YP) == [-0.5, 0.0, 1.0]
    assert _compute_residuals(_EMPTY, _EMPTY) == []
    # ragged inputs truncate to the shorter run
    assert _compute_residuals(np.array([1.0, 2.0, 3.0]), np.array([1.0, 1.0])) == [0.0, 1.0]


def test_the_residuals_contract_refuses_the_flipped_sign():
    def flipped(y_true: np.ndarray, y_pred: np.ndarray) -> list[float]:
        """The broken shape: predicted minus actual."""
        n = min(len(y_true), len(y_pred))
        mask = ~(np.isnan(y_true[:n]) | np.isnan(y_pred[:n]))
        return (y_pred[:n][mask] - y_true[:n][mask]).tolist()

    assert flipped(_YT, _YP) == [0.5, 0.0, -1.0], "same length, opposite sign"
    try:
        RESIDUALS_CONTRACT.check(flipped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the flipped sign.
        pass
    else:
        raise AssertionError("the clause accepted predicted-minus-actual")


def test_the_split_is_a_temporal_prefix_with_nothing_lost():
    series = np.arange(10.0)
    train, test = _split_train_test(series)
    assert train.tolist() == [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]
    assert test.tolist() == [8.0, 9.0]
    assert np.concatenate([train, test]).tolist() == series.tolist()
    # a single point goes entirely to train; an empty series gives two empties
    assert [a.tolist() for a in _split_train_test(np.array([1.0]))] == [[1.0], []]
    assert [a.tolist() for a in _split_train_test(_EMPTY)] == [[], []]
    # the explicit test_frac is honoured
    assert [len(a) for a in _split_train_test(series, 0.5)] == [5, 5]


def test_the_split_contract_refuses_a_shuffled_body():
    def shuffled(series: np.ndarray, test_frac: float = 0.15):
        """The broken shape: the right sizes, but the order destroyed."""
        n = len(series)
        split = max(1, int(n * (1 - test_frac)))
        shuffled_series = series[::-1]
        return shuffled_series[:split], shuffled_series[split:]

    train, test = shuffled(np.arange(10.0))
    assert (len(train), len(test)) == (8, 2), "the sizes look right"
    assert (train.tolist() + test.tolist()) != list(np.arange(10.0)), "the order is not"
    try:
        SPLIT_CONTRACT.check(shuffled)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a non-temporal split.
        pass
    else:
        raise AssertionError("the clause accepted a shuffled split")


def test_a_short_forecast_clamps_and_never_yields_nans():
    """The discriminating rule: a 2-step forecast still publishes four finite numbers."""
    values = _horizon_values(_SHORT)
    assert values == {"1d": 10.0, "5d": 20.0, "21d": 20.0, "252d": 20.0}
    assert all(math.isfinite(v) for v in values.values())
    assert _horizon_values(_LONG) == {"1d": 1.0, "5d": 5.0, "21d": 21.0, "252d": 252.0}
    assert _horizon_values(None) == {}
    assert _horizon_values(_EMPTY) == {}


def test_the_horizon_contract_refuses_an_off_by_one_slice():
    def off_by_one(forecast):
        """The broken shape: forecast[h] instead of forecast[h - 1]."""
        if forecast is None or len(forecast) == 0:
            return {}
        return {label: float(forecast[min(h, len(forecast) - 1)]) for label, h in HORIZONS.items()}

    got = off_by_one(_LONG)
    assert got != _horizon_values(_LONG), "every horizon is one step late"
    try:
        HORIZON_CONTRACT.check(off_by_one)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the shifted slice.
        pass
    else:
        raise AssertionError("the clause accepted an off-by-one horizon slice")


def test_the_horizon_contract_refuses_a_dict_of_nans():
    def nans_for_short(forecast):
        """The broken shape the docstring explicitly forbids: NaNs instead of clamping."""
        if forecast is None or len(forecast) == 0:
            return {}
        return {
            label: float(forecast[h - 1]) if h - 1 < len(forecast) else float("nan")
            for label, h in HORIZONS.items()
        }

    assert math.isnan(nans_for_short(_SHORT)["252d"])
    try:
        HORIZON_CONTRACT.check(nans_for_short)
    except (ContractViolation, IndexError):
        # INTENTIONAL: the clause must refuse the dict of NaNs.
        pass
    else:
        raise AssertionError("the clause accepted a dict of NaNs")
