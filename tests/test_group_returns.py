"""Qlib's `long-short` / `long-average` group spreads (O8).

Research + comparison: `plans/o8-group-returns-plan.md`. Donor: `microsoft/qlib`
`contrib/report/analysis_model/analysis_model_performance.py:22` `_group_return`:

    t_df["long-short"]   = t_df["Group1"] - t_df["Group%d" % N]
    t_df["long-average"] = t_df["Group1"] - pred_label.groupby(level="datetime")["label"].mean()

`Group1` is the **top score** bucket. Our `quantile_spreads` labels the **lowest** rank bucket
`q1`, so the same quantities are `qN - q1` and `qN - mean(all)`. That inversion is the trap in
this change: get it backwards and every spread flips sign while still looking plausible, so the
sign is asserted here rather than described.

The bucketing engine is deliberately NOT ported: Qlib slices positionally
(`len(x)//N*i`), which breaks under heavy ties; ours uses `pd.qcut` on ranks and takes the
bucket count as a parameter. That part of ours is better, and the plan records why.
"""

from __future__ import annotations

import math

import pytest

from operator1.monitoring.prediction_ledger import cross_sectional_ic


def _rec(date: str, company: str, point: float, realised: float, horizon: str = "5d") -> dict:
    """One ledger row: the cross-section ranks on `point`, the score is `realised`."""
    return {
        "target_date": date,
        "company": company,
        "market_id": "ca_sedar",
        "horizon": horizon,
        "point": point,
        "realised": realised,
    }


def _panel(informative: bool, n_companies: int = 20, n_dates: int = 5) -> list[dict]:
    """A cross-section where the forecast ranking either matches outcomes or is reversed.

    `informative=True`  -> higher forecast, higher realised  (top bucket wins the spread)
    `informative=False` -> higher forecast, LOWER realised   (top bucket loses)
    """
    rows: list[dict] = []
    for d in range(n_dates):
        date = f"2024-01-{d + 1:02d}"
        for i in range(n_companies):
            point = float(i)  # rank key
            realised = float(i) * 0.01 if informative else float(n_companies - i) * 0.01
            rows.append(_rec(date, f"C{i:02d}", point, realised))
    return rows


# ---------------------------------------------------------------------------
# The formulas, exactly as Qlib defines them
# ---------------------------------------------------------------------------


def test_long_short_is_top_bucket_minus_bottom_bucket() -> None:
    """`long_short == mean(top bucket) - mean(bottom bucket)`, computed by hand here."""
    out = cross_sectional_ic(_panel(informative=True), n_buckets=5, min_instruments=5)
    spreads = out["quantile_spreads"]
    assert spreads, f"no buckets produced: {out}"
    keys = sorted(spreads)  # q1 lowest .. qN highest
    expected = spreads[keys[-1]] - spreads[keys[0]]
    assert out["long_short"] == pytest.approx(expected, abs=1e-5), (
        f"long_short {out['long_short']} != top {spreads[keys[-1]]} - bottom {spreads[keys[0]]}"
    )


def test_long_short_is_positive_when_the_forecast_is_informative() -> None:
    """THE sign test. If the q-order convention were inverted, this would go negative.

    Qlib writes `Group1 - GroupN` (descending); we label ascending, so the equivalent is
    `qN - q1`. Backwards, an informative forecast would report a *negative* spread.
    """
    out = cross_sectional_ic(_panel(informative=True), n_buckets=5, min_instruments=5)
    assert out["long_short"] > 0, (
        f"an informative forecast produced long_short={out['long_short']} -- the bucket "
        f"order is inverted (see the module docstring)"
    )


def test_long_short_is_negative_when_the_forecast_is_reversed() -> None:
    """The mirror: a forecast that ranks outcomes backwards must report a negative spread.

    Without this, a hardcoded positive sign would pass the informative test.
    """
    out = cross_sectional_ic(_panel(informative=False), n_buckets=5, min_instruments=5)
    assert out["long_short"] < 0, f"a reversed forecast produced long_short={out['long_short']}"


def test_long_average_is_top_bucket_minus_the_cross_sectional_mean() -> None:
    """`long_average == mean(top bucket) - mean(all realised)`, per Qlib.

    The mean must be over the **realised** outcomes, not the forecasts: subtracting a forecast
    level from an outcome bucket would mix two scales.
    """
    rows = _panel(informative=True)
    out = cross_sectional_ic(rows, n_buckets=5, min_instruments=5)
    spreads = out["quantile_spreads"]
    keys = sorted(spreads)
    all_realised = [r["realised"] for r in rows]
    expected = spreads[keys[-1]] - (sum(all_realised) / len(all_realised))
    assert out["long_average"] == pytest.approx(expected, abs=1e-5), (
        f"long_average {out['long_average']} != top {spreads[keys[-1]]} - mean realised "
        f"{sum(all_realised) / len(all_realised)}"
    )


def test_long_average_is_smaller_than_long_short_for_monotone_buckets() -> None:
    """For a monotone panel the bottom bucket is below the mean, so long_short > long_average.

    A structural relation, not a tolerance: it would break if the two formulas were confused.
    """
    out = cross_sectional_ic(_panel(informative=True), n_buckets=5, min_instruments=5)
    assert out["monotonic"] is True
    assert out["long_short"] > out["long_average"]


# ---------------------------------------------------------------------------
# nan, never 0
# ---------------------------------------------------------------------------


def test_single_bucket_yields_nan_not_zero() -> None:
    """One bucket makes top == bottom, so the arithmetic gives 0 -- meaningless, so nan."""
    out = cross_sectional_ic(_panel(informative=True), n_buckets=1, min_instruments=5)
    assert math.isnan(out["long_short"]), f"expected nan, got {out['long_short']}"
    assert math.isnan(out["long_average"]), f"expected nan, got {out['long_average']}"


def test_no_cross_sections_yields_nan_not_zero() -> None:
    """An empty panel must not report a spread of 0 (which reads as 'measured and flat')."""
    out = cross_sectional_ic([], n_buckets=5, min_instruments=5)
    assert math.isnan(out["long_short"])
    assert math.isnan(out["long_average"])


def test_too_few_instruments_per_date_yields_nan() -> None:
    """Below `min_instruments` the cross-section is skipped, so no buckets and no spread."""
    rows = [_rec("2024-01-01", f"C{i}", float(i), float(i) * 0.01) for i in range(3)]
    out = cross_sectional_ic(rows, n_buckets=5, min_instruments=10)
    assert math.isnan(out["long_short"])
    assert math.isnan(out["long_average"])


# ---------------------------------------------------------------------------
# Non-regression: every existing key survives
# ---------------------------------------------------------------------------


def test_existing_keys_are_preserved() -> None:
    out = cross_sectional_ic(_panel(informative=True), n_buckets=5, min_instruments=5)
    for key in (
        "n_cross_sections",
        "mean_rank_ic",
        "median_rank_ic",
        "rank_ic_by_date",
        "quantile_spreads",
        "monotonic",
        "horizon",
        "n_instruments_total",
    ):
        assert key in out, f"cross_sectional_ic lost {key!r}"
    # The two new fields are additive.
    assert "long_short" in out and "long_average" in out
