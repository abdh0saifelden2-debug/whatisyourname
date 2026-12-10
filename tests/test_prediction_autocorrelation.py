"""Prediction autocorrelation: is the model still reacting to new data?

Borrowed in idea from Qlib's ``contrib/eva/alpha.py::pred_autocorr``. Their
version correlates a cross-section of instruments; ours is one company over time,
so the correlation runs along the ``as_of`` axis per variable.

Why this exists at all: every other metric in the ledger is blind to a model that
has stopped reacting. An echoing forecast (yesterday's value repeated) has the
same MAE, the same coverage and the same hit rate as an honest one *until the
market moves*, at which point it is wrong everywhere at once.

Two behaviours here are deliberately not what a naive reading of "autocorrelation"
would suggest, and both were found by running it rather than assuming:

1. **A constant forecast gives ``nan``, not 1.0.** ``Series.autocorr`` on a flat
   series is undefined. A caller testing ``ac > 0.95`` would therefore miss the
   most stale signal possible, so ``constant=True`` is reported separately and is
   the flag to check first.
2. **A deterministic ramp also gives 1.0.** A linear trend correlates with itself
   at every lag, so a high ``ac`` is evidence of *low variation*, not proof of
   staleness. ``n_distinct`` lets a caller tell the two apart.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.monitoring.prediction_ledger import prediction_autocorrelation


def _series(values: list[float], variable: str = "close") -> list[dict]:
    return [
        {
            "variable": variable,
            "as_of": f"2024-01-{i + 1:02d}",
            "point": v,
            "horizon": "1d",
        }
        for i, v in enumerate(values)
    ]


# ---------------------------------------------------------------------------
# The failure modes it is meant to catch


def test_a_constant_forecast_is_flagged_as_constant():
    """The worst case: the model outputs the same number every day.

    Its autocorrelation is undefined, so the *flag* has to carry the signal.
    """
    out = prediction_autocorrelation(_series([100.0] * 10))
    assert out["close"]["constant"] is True
    assert out["close"]["n_distinct"] == 1
    assert np.isnan(out["close"]["ac"]), "a flat series has no defined autocorrelation"


def test_a_reacting_forecast_is_not_flagged():
    out = prediction_autocorrelation(_series([100.0 + i for i in range(10)]))
    assert out["close"]["constant"] is False
    assert out["close"]["n_distinct"] == 10


def test_a_noisy_forecast_has_low_or_negative_autocorrelation():
    rng = np.random.default_rng(0)
    values = list(100.0 + rng.normal(0, 1, 40))
    out = prediction_autocorrelation(_series(values))
    assert abs(out["close"]["ac"]) < 0.6


def test_a_mean_reverting_forecast_gives_negative_autocorrelation():
    values = [100.0, 101.0] * 10
    out = prediction_autocorrelation(_series(values))
    assert out["close"]["ac"] < -0.5


# ---------------------------------------------------------------------------
# The false positive a naive reading would produce


def test_a_deterministic_ramp_gives_one_but_is_not_stale():
    """A perfect trend correlates with itself; that is not staleness.

    Pinned so nobody later "fixes" the high value by clamping it -- the
    distinction is carried by ``n_distinct``.
    """
    out = prediction_autocorrelation(_series([100.0 + i for i in range(10)]))
    assert out["close"]["ac"] == pytest.approx(1.0)
    assert out["close"]["n_distinct"] == 10, "the ramp must be distinguishable from a constant"
    assert out["close"]["constant"] is False


# ---------------------------------------------------------------------------
# Structure and edges


def test_horizons_on_one_day_are_not_stacked_as_days():
    """Several horizons for the same as_of must collapse to one observation.

    If they did not, the correlation would be computed across horizons rather
    than across time and would be meaningless.
    """
    rows = []
    for i in range(6):
        for horizon, point in (("1d", 100.0 + i), ("5d", 200.0 + i)):
            rows.append(
                {
                    "variable": "close",
                    "as_of": f"2024-01-{i + 1:02d}",
                    "point": point,
                    "horizon": horizon,
                }
            )
    out = prediction_autocorrelation(rows)
    assert out["close"]["n"] == 6, "6 distinct days, not 12 records"


def test_variables_are_reported_separately():
    rows = _series([100.0 + i for i in range(6)], variable="close")
    rows += _series([50.0] * 6, variable="revenue")
    out = prediction_autocorrelation(rows)
    assert set(out) == {"close", "revenue"}
    assert out["revenue"]["constant"] is True
    assert out["close"]["constant"] is False


def test_too_few_points_reports_nan_not_a_number():
    out = prediction_autocorrelation(_series([100.0, 101.0]))
    assert np.isnan(out["close"]["ac"])
    assert out["close"]["n"] == 2


def test_empty_input_is_not_an_error():
    assert prediction_autocorrelation([]) == {}


def test_records_without_a_point_are_skipped():
    rows = _series([100.0 + i for i in range(6)])
    rows.append({"variable": "close", "as_of": "2024-02-01", "point": None, "horizon": "1d"})
    out = prediction_autocorrelation(rows)
    assert out["close"]["n"] == 6, "a record with no point must not count"


def test_never_reports_zero_for_an_undefined_case():
    """0 reads as 'definitely not stale'; nan reads as 'unknown'."""
    out = prediction_autocorrelation(_series([1.0, 1.0, 1.0]))
    assert out["close"]["ac"] != 0.0


def test_summarise_surfaces_the_metric():
    """The function must actually reach the report, not just exist."""
    from operator1.monitoring.prediction_ledger import summarise

    rows = [
        {
            "variable": "close",
            "as_of": f"2024-01-{i + 1:02d}",
            "target_date": f"2024-02-{i + 1:02d}",
            "point": 100.0 + i,
            "realised": 100.0 + i + 0.5,
            "lower": 99.0,
            "upper": 102.0,
            "horizon": "1d",
        }
        for i in range(6)
    ]
    report = summarise(rows)
    assert "prediction_autocorrelation" in report
    assert "close" in report["prediction_autocorrelation"]
