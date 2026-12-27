"""Qlib's cumulative-return and spread-distribution charts (O8b).

Research + comparison: `plans/o8b-group-return-charts-plan.md`. Donor: `microsoft/qlib`
`contrib/report/analysis_model/analysis_model_performance.py:22` `_group_return`, which builds

    t_df = pd.DataFrame({"Group%d" % (i+1): ...groupby(level="datetime")["label"].mean()})
    group_scatter_figure = ScatterGraph(t_df.cumsum(), ...)          # cumulative by group
    group_hist_figure = SubplotsGraph(t_df[["long-short","long-average"]], ...)  # distribution

**Both figures need a DATE AXIS.** O8 added the aggregate spreads; without per-date groups
neither chart can be drawn at all — a pooled mean cannot be cumulated, and one scalar is not a
distribution. So O8b adds `quantile_spreads_by_date` / `long_short_by_date` /
`long_average_by_date`, and the two charts consume them.

The contract held throughout: return `None` when the data is absent, never a flat line that would
imply "nothing changed over time".
"""

from __future__ import annotations

import math

import pytest

from operator1.monitoring.evaluation_charts import (
    CHART_FUNCTIONS,
    DEFAULT_CHARTS,
    build_charts,
    cumulative_group_returns,
    group_spread_distribution,
)
from operator1.monitoring.prediction_ledger import cross_sectional_ic


def _rec(date: str, company: str, point: float, realised: float) -> dict:
    return {
        "target_date": date,
        "company": company,
        "market_id": "ca_sedar",
        "horizon": "5d",
        "point": point,
        "realised": realised,
    }


def _panel(n_dates: int = 6, n_companies: int = 20, informative: bool = True) -> list[dict]:
    """Higher forecast -> higher realised (top bucket wins) when `informative`."""
    rows: list[dict] = []
    for d in range(n_dates):
        date = f"2024-02-{d + 1:02d}"
        for i in range(n_companies):
            realised = float(i) * 0.01 if informative else float(n_companies - i) * 0.01
            rows.append(_rec(date, f"C{i:02d}", float(i), realised))
    return rows


def _report(rows: list[dict]) -> dict:
    """A metrics report shaped the way `summarise` builds one."""
    return {"cross_sectional": {"5d": cross_sectional_ic(rows, n_buckets=5, min_instruments=5)}}


# ---------------------------------------------------------------------------
# The data shape both charts require
# ---------------------------------------------------------------------------


def test_per_date_bucket_means_exist_for_every_cross_section() -> None:
    """The gap O8 left: an aggregate with no date axis.

    Measured before O8b: `quantile_spreads` only, with no per-date structure anywhere except
    `rank_ic_by_date` (IC, not buckets).
    """
    out = cross_sectional_ic(_panel(n_dates=6), n_buckets=5, min_instruments=5)
    by_date = out["quantile_spreads_by_date"]
    assert isinstance(by_date, dict) and len(by_date) == 6, (
        f"expected one entry per scored cross-section, got {len(by_date) if by_date else 0}"
    )
    for date, row in by_date.items():
        assert set(row) == {"q1", "q2", "q3", "q4", "q5"}, f"{date} buckets: {sorted(row)}"


def test_per_date_long_short_matches_the_formula_per_date() -> None:
    """`long_short_by_date[d] == top(d) - bottom(d)`, Qlib's formula applied per date."""
    out = cross_sectional_ic(_panel(n_dates=6), n_buckets=5, min_instruments=5)
    by_date = out["quantile_spreads_by_date"]
    for date, ls in out["long_short_by_date"].items():
        row = by_date[date]
        assert ls == pytest.approx(row["q5"] - row["q1"], abs=1e-5)


def test_aggregate_equals_the_mean_of_per_date_when_counts_are_equal() -> None:
    """The documented relationship (plan Part 3 Pass 2).

    With equal bucket sizes the pooled mean and the average of per-date means coincide. They
    legitimately differ when bucket sizes vary, so this asserts the equal-count case rather than
    claiming universal equality -- and the aggregate stays the definition of record.
    """
    out = cross_sectional_ic(_panel(n_dates=6), n_buckets=5, min_instruments=5)
    by_date = out["quantile_spreads_by_date"]
    for bucket in ("q1", "q3", "q5"):
        per_date = [row[bucket] for row in by_date.values() if bucket in row]
        assert out["quantile_spreads"][bucket] == pytest.approx(
            sum(per_date) / len(per_date), abs=1e-5
        )


# ---------------------------------------------------------------------------
# The cumulative chart
# ---------------------------------------------------------------------------


def test_cumulative_chart_renders_one_line_per_bucket() -> None:
    fig = cumulative_group_returns(_report(_panel(n_dates=6)))
    assert fig is not None, "the cumulative chart did not render on a populated report"
    assert len(fig.data) == 5, f"expected 5 bucket lines, got {len(fig.data)}"


def test_cumulative_series_is_monotone_for_an_informative_top_bucket() -> None:
    """A cumulative sum of positive per-date means must rise.

    Uses the top bucket, whose per-date mean is positive by construction, so a decreasing tail
    would mean the cumulation is wrong (e.g. reset per date).
    """
    fig = cumulative_group_returns(_report(_panel(n_dates=6, informative=True)))
    assert fig is not None
    top = next(t for t in fig.data if t.name == "q5")
    ys = list(top.y)
    assert len(ys) >= 2
    assert all(ys[i] <= ys[i + 1] for i in range(len(ys) - 1)), f"cumulative fell over: {ys}"


def test_cumulative_chart_returns_none_for_an_aggregate_only_block() -> None:
    """Old reports (pre-O8b) have no per-date series: None, never a flat line."""
    report = {
        "cross_sectional": {
            "5d": {
                "quantile_spreads": {"q1": 0.01, "q5": 0.02},
                "long_short": 0.01,
                "long_average": 0.005,
            }
        }
    }
    assert cumulative_group_returns(report) is None


# ---------------------------------------------------------------------------
# The distribution chart
# ---------------------------------------------------------------------------


def test_distribution_chart_renders_two_histograms() -> None:
    fig = group_spread_distribution(_report(_panel(n_dates=6)))
    assert fig is not None, "the distribution chart did not render on a populated report"
    names = {t.name for t in fig.data}
    assert names == {"long-short", "long-average"}, f"traces: {names}"


def test_distribution_chart_returns_none_without_per_date_spreads() -> None:
    report = {"cross_sectional": {"5d": {"long_short": 0.01, "long_average": 0.005}}}
    assert group_spread_distribution(report) is None


def test_distribution_is_nan_free() -> None:
    """A histogram built on nan x-values renders nothing -- guard it explicitly."""
    fig = group_spread_distribution(_report(_panel(n_dates=6)))
    assert fig is not None
    for trace in fig.data:
        assert all(not math.isnan(float(v)) for v in trace.x), f"{trace.name} contains nan"


# ---------------------------------------------------------------------------
# Registration and the shared contract
# ---------------------------------------------------------------------------


def test_both_charts_are_registered_and_default() -> None:
    for name in ("cumulative_group_returns", "group_spread_distribution"):
        assert name in CHART_FUNCTIONS, f"{name} is not registered"
        assert name in DEFAULT_CHARTS, f"{name} is not in the default set"


def test_build_charts_skips_both_on_an_empty_report() -> None:
    """The dashboard contract: missing data skips a chart, it does not raise or blank the page."""
    out = build_charts({})
    for name in ("cumulative_group_returns", "group_spread_distribution"):
        assert name not in out, f"{name} rendered on an empty report"


def test_build_charts_includes_both_on_a_populated_report() -> None:
    out = build_charts(_report(_panel(n_dates=6)))
    for name in ("cumulative_group_returns", "group_spread_distribution"):
        assert name in out, f"{name} missing from a populated report: {sorted(out)}"
