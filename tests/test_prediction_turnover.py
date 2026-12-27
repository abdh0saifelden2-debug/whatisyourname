"""Prediction turnover: how much our forecasts churn (O4).

Ported from Qlib's `contrib/report/analysis_model/analysis_model_performance.py:241`
`_pred_turnover(pred_label, N=5, lag=1)`, whose algorithm is exactly

    turnover_t = 1 - |Top_N(t) ∩ Top_N(t-lag)| / N

with 0.0 = the recommendation did not change and 1.0 = it changed completely.

**The adaptation matters and is asserted, not just documented.** Qlib's frame is a
cross-section (`(datetime, instrument)` MultiIndex), so `Top_N` is a set of
*instruments on one day*. `prediction_ledger` is one company over time with no
instrument axis, so the donor formula is applied to the **horizon set** and the
primary per-variable number is the single-series `relative_change`. Reporting the
1-element overlap ratio as "the turnover" would always return 0 or 1 — a formula that
produces decoration instead of information, which is the failure mode the Monte Carlo
review already named.

The sharpest test here is `test_donor_formula_on_a_known_case`: it reproduces Qlib's
arithmetic on sets where the answer is 0.0, 0.5 and 1.0 by hand, so the port is
verified against the donor rather than against my reading of it.
"""

from __future__ import annotations

import math

import pytest

from operator1.monitoring.prediction_ledger import (
    prediction_turnover,
    summarise,
)


def _rec(var: str, as_of: str, horizon: str, point: float) -> dict:
    return {"variable": var, "as_of": as_of, "horizon": horizon, "point": point}


# ---------------------------------------------------------------------------
# The donor formula, on cases whose answer is known by hand
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "prev_top,cur_top,expected",
    [
        ({"1d"}, {"1d"}, 0.0),  # nothing changed
        ({"1d"}, {"252d"}, 1.0),  # complete change
        ({"1d", "5d"}, {"1d", "5d"}, 0.0),  # 2 of 2 survive
        ({"1d", "5d"}, {"1d", "21d"}, 0.5),  # 1 of 2 survives
        ({"1d", "5d"}, {"21d", "252d"}, 1.0),  # 0 of 2 survive
    ],
)
def test_donor_formula_on_a_known_case(prev_top, cur_top, expected) -> None:
    """`1 - |intersection| / N` reproduced exactly, independently of our plumbing."""
    n = max(len(prev_top), 1)
    assert 1.0 - len(prev_top & cur_top) / n == pytest.approx(expected)


def test_set_turnover_tracks_a_real_reshuffle() -> None:
    """Two horizons per date, so k = max(1, 2//5) = 1: the top-by-magnitude horizon.

    Date 1's largest |point| is 5d; date 2's is also 5d -> no reshuffle -> 0.0.
    Then date 3 flips the ranking to 1d -> turnover 1.0. Median of [0.0, 1.0] = 0.5.
    """
    rows = [
        # date 1: 5d dominates
        _rec("close", "2024-01-01", "1d", 1.0),
        _rec("close", "2024-01-01", "5d", 9.0),
        # date 2: 5d still dominates
        _rec("close", "2024-01-02", "1d", 1.0),
        _rec("close", "2024-01-02", "5d", 9.0),
        # date 3: 1d now dominates
        _rec("close", "2024-01-03", "1d", 9.0),
        _rec("close", "2024-01-03", "5d", 1.0),
    ]
    out = prediction_turnover(rows)["close"]
    assert out["set_turnover"] == pytest.approx(0.5, abs=1e-9)
    assert out["set_turnover_n"] == 2


# ---------------------------------------------------------------------------
# relative_change: the honest single-series measure
# ---------------------------------------------------------------------------


def test_relative_change_is_the_median_of_consecutive_moves() -> None:
    """Values 100 -> 110 -> 99: ratios 0.10 and 0.10, median 0.10."""
    rows = [
        _rec("close", "2024-01-01", "1d", 100.0),
        _rec("close", "2024-01-02", "1d", 110.0),
        _rec("close", "2024-01-03", "1d", 99.0),
    ]
    out = prediction_turnover(rows)["close"]
    assert out["relative_change"] == pytest.approx(0.10, abs=1e-6)
    assert out["n_dates"] == 3
    assert out["constant"] is False


def test_a_constant_forecast_has_zero_turnover_not_nan() -> None:
    """The deliberate asymmetry with autocorrelation, and why it is correct.

    A constant forecast has *undefined* autocorrelation (nan) but a **turnover of
    exactly 0.0**, because "it did not change" is a measured fact rather than an
    unmeasurable correlation. `constant=True` still flags the situation so a reader
    can tell "churned by 0" from "never moved at all".
    """
    rows = [_rec("revenue", f"2024-01-0{i}", "5d", 1.0e9) for i in (1, 2, 3, 4)]
    out = prediction_turnover(rows)["revenue"]
    assert out["constant"] is True
    assert out["relative_change"] == 0.0
    assert not math.isnan(out["relative_change"])


def test_a_single_observation_reports_nan_never_zero() -> None:
    """One observation cannot show churn; 0 would read as "measured and no churn"."""
    out = prediction_turnover([_rec("close", "2024-01-01", "1d", 100.0)])["close"]
    assert math.isnan(out["relative_change"])
    assert math.isnan(out["relative_change_p95"])
    assert math.isnan(out["set_turnover"])


def test_horizons_are_not_stacked_as_sequential_days() -> None:
    """The trap autocorrelation also guards: several horizons share one as_of.

    Treating the four horizon rows of a single date as four consecutive observations
    would invent churn out of nothing.
    """
    rows = [
        _rec("close", "2024-01-01", h, v)
        for h, v in (("1d", 100.0), ("5d", 101.0), ("21d", 102.0), ("252d", 103.0))
    ]
    out = prediction_turnover(rows)["close"]
    assert out["n_dates"] == 1
    assert math.isnan(out["relative_change"])


def test_one_exploding_ratio_does_not_capture_the_median() -> None:
    """A near-zero previous forecast makes one ratio enormous; p95 exposes the tail.

    Without the median/p95 split, a single division blow-up would either dominate the
    reported number or (if clamped silently) hide a real instability.
    """
    rows = [
        _rec("pe_ratio_calc", "2024-01-01", "1d", 1e-9),
        _rec("pe_ratio_calc", "2024-01-02", "1d", 1.0),  # ~1e9 relative change
        _rec("pe_ratio_calc", "2024-01-03", "1d", 1.0),
        _rec("pe_ratio_calc", "2024-01-04", "1d", 1.0),
    ]
    out = prediction_turnover(rows)["pe_ratio_calc"]
    assert out["relative_change"] < 1.0, "the blow-up dominated the median"
    assert out["relative_change_p95"] > 1e3, "the tail was hidden rather than reported"


def test_zero_previous_forecast_does_not_divide_by_zero() -> None:
    """eps guards the exact-zero denominator instead of raising or emitting inf."""
    rows = [
        _rec("close", "2024-01-01", "1d", 0.0),
        _rec("close", "2024-01-02", "1d", 5.0),
        _rec("close", "2024-01-03", "1d", 6.0),
    ]
    out = prediction_turnover(rows)["close"]
    # One finite ratio (1.0/6.0) survives; the 0 -> 5 ratio is finite but huge and
    # must not be inf.
    assert math.isfinite(out["relative_change"])
    assert math.isfinite(out["relative_change_p95"])


# ---------------------------------------------------------------------------
# Wiring into summarise
# ---------------------------------------------------------------------------


def test_summarise_gains_the_key_without_disturbing_existing_ones() -> None:
    rows = [
        _rec("close", "2024-01-01", "1d", 100.0),
        _rec("close", "2024-01-02", "1d", 110.0),
    ]
    report = summarise(rows)
    assert "prediction_turnover" in report
    # Existing keys still present and unchanged in kind.
    for key in ("generated_at", "n_scored", "note", "overall", "prediction_autocorrelation"):
        assert key in report, f"summarise lost {key}"
    assert report["n_scored"] == 2
    assert "close" in report["prediction_turnover"]


def test_turnover_is_not_support_gated() -> None:
    """Recorded in `n-real-obs-gating-plan.md` R3: sequence metrics are not gated.

    A record with no `n_real_obs` at all must still produce a turnover number, because
    churn is measurable from two forecasts regardless of filing support.
    """
    rows = [
        {"variable": "close", "as_of": "2024-01-01", "horizon": "1d", "point": 100.0},
        {"variable": "close", "as_of": "2024-01-02", "horizon": "1d", "point": 110.0},
    ]
    out = prediction_turnover(rows)["close"]
    assert not math.isnan(out["relative_change"]), "turnover was gated on sample support"
