"""Tests for the evaluation charts and the coverage-gap helper.

Two properties matter more than the rest, and both are unusual:

1. **The empty report is the current state, not an edge case.**
   ``cache/prediction_metrics.json`` reports ``n_scored: 0``, so every chart must
   return ``None`` rather than raise. A chart that throws on the real workspace
   would break the Accuracy page on first visit.

2. **A frozen interval must be visible.**
   The ``abs_cap`` bug clamped the half-width to ``|point|/2``, so every horizon
   reported the same width. The calibration-plane chart is the thing that makes
   that visible, and :func:`test_collapsed_widths_stack_vertically` pins it --
   the same failure the Lean proof in ``formal/Interval.lean`` establishes
   algebraically.
"""

from __future__ import annotations

import json
import math

import plotly.graph_objects as go
import pytest

from operator1.monitoring import evaluation_charts as ec
from operator1.monitoring import prediction_ledger as pl

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _horizon(coverage: float, width: float, n: int = 40) -> dict:
    return {
        "n_scored": n,
        "coverage": coverage,
        "coverage_n": n,
        "mean_width": width,
        "mean_width_n": n,
        "winkler_score": width * 3,
        "coverage_width_criterion": width + abs(coverage - 0.90),
        "hit_rate": 0.55,
        "hit_rate_n": n,
    }


@pytest.fixture
def empty_report() -> dict:
    """The shape ``summarise([])`` produces -- what a fresh workspace holds.

    Deliberately synthetic rather than read from cache/prediction_metrics.json:
    that file changes as soon as anything is scored, and a test that reads it
    would silently stop exercising the empty case the moment real data exists.
    (It did exactly that once the first predictions were scored.)
    """
    return {
        "generated_at": "2026-01-01T00:00:00+00:00",
        "n_scored": 0,
        "note": "Measurement only -- no gates. Small samples report nan, never 0.",
        "overall": {
            "n_scored": 0,
            "mae": float("nan"),
            "coverage": float("nan"),
            "coverage_n": 0,
            "mean_width": float("nan"),
            "winkler_score": float("nan"),
            "coverage_width_criterion": float("nan"),
            "hit_rate": float("nan"),
        },
        "by_horizon": {},
        "by_model_used": {},
        "by_n_real_obs": {},
        "size_stratified_coverage": {},
        "cross_sectional": {},
    }


@pytest.fixture
def healthy_report() -> dict:
    """Widths grow with horizon and coverage sits near nominal."""
    return {
        "n_scored": 120,
        "by_horizon": {
            "1d": _horizon(0.89, 0.010),
            "5d": _horizon(0.91, 0.024),
            "21d": _horizon(0.88, 0.051),
        },
        "size_stratified_coverage": {"0-19": 0.87, "20-99": 0.90, "100+": 0.91},
    }


@pytest.fixture
def collapsed_report() -> dict:
    """The abs_cap signature: identical coverage, identical width at every horizon."""
    return {
        "n_scored": 120,
        "by_horizon": {
            "1d": _horizon(0.90, 0.500),
            "5d": _horizon(0.90, 0.500),
            "21d": _horizon(0.90, 0.500),
        },
        "size_stratified_coverage": {"0+": 0.90},
    }


@pytest.fixture
def cross_sectional_report() -> dict:
    """Enough peers to form real cross-sections."""
    return {
        "n_scored": 60,
        "by_horizon": {"5d": _horizon(0.90, 0.02, n=60)},
        "cross_sectional": {
            "5d": {
                "n_cross_sections": 4,
                "mean_rank_ic": 0.12,
                "median_rank_ic": 0.10,
                "rank_ic_by_date": {
                    "2026-01-05": 0.15,
                    "2026-01-12": 0.08,
                    "2026-01-19": 0.20,
                    "2026-01-26": 0.05,
                },
                "quantile_spreads": {"0": -0.01, "1": 0.0, "2": 0.01, "3": 0.02, "4": 0.04},
                "monotonic": True,
                "horizon": "5d",
                "n_instruments_total": 7,
            }
        },
    }


# ---------------------------------------------------------------------------
# The empty case: must be graceful, because it is the real one
# ---------------------------------------------------------------------------


def test_empty_report_builds_no_charts(empty_report):
    """A report with no scored predictions yields zero charts and no exception."""
    assert empty_report["n_scored"] == 0
    assert ec.build_charts(empty_report) == {}


def test_none_report_is_handled():
    assert ec.build_charts(None) == {}


def test_every_chart_tolerates_the_empty_report(empty_report):
    """No single chart may raise on empty data, only return None."""
    for name, (fn, _desc) in ec.CHART_FUNCTIONS.items():
        assert fn(empty_report) is None, f"{name} returned something on empty data"


def test_every_chart_tolerates_an_empty_dict():
    for name, (fn, _desc) in ec.CHART_FUNCTIONS.items():
        assert fn({}) is None, f"{name} raised or returned data for {{}}"


def test_nan_metrics_are_treated_as_absent():
    """summarise() stores nan, never 0 -- a nan must not become a zero bar."""
    report = {"by_horizon": {"5d": {"coverage": float("nan"), "mean_width": float("nan")}}}
    assert ec.coverage_vs_nominal(report) is None
    assert ec.width_by_horizon(report) is None


# ---------------------------------------------------------------------------
# Populated reports
# ---------------------------------------------------------------------------


def test_healthy_report_builds_expected_charts(healthy_report):
    built = ec.build_charts(healthy_report)
    for name in (
        "coverage_vs_nominal",
        "coverage_width_scatter",
        "width_by_horizon",
        "cwc_series",
        "size_stratified_coverage",
        "hit_rate_series",
    ):
        assert name in built, f"{name} missing"
        assert isinstance(built[name], go.Figure)


def test_coverage_chart_marks_the_nominal_level(healthy_report):
    fig = ec.coverage_vs_nominal(healthy_report)
    ys = [t for t in fig.data if getattr(t, "mode", "") == "lines+markers"]
    assert ys, "nominal reference line missing"
    assert list(ys[0].y) == [ec.NOMINAL_COVERAGE] * 3


def test_horizons_are_ordered_by_trading_days(healthy_report):
    """1d before 5d before 21d -- not alphabetically."""
    fig = ec.coverage_vs_nominal(healthy_report)
    assert list(fig.data[0].x) == ["1d", "5d", "21d"]


def test_collapsed_widths_stack_vertically(collapsed_report, healthy_report):
    """The abs_cap signature: frozen widths must be visible as a vertical stack.

    This is the chart's reason to exist. Under the bug every horizon reported the
    same half-width, so the calibration plane collapses to a vertical line at one
    x-value -- while coverage stays pinned at nominal, which is exactly why
    coverage alone could not have caught it.
    """
    collapsed = ec.coverage_width_scatter(collapsed_report)
    healthy = ec.coverage_width_scatter(healthy_report)

    c_widths = list(collapsed.data[0].x)
    h_widths = list(healthy.data[0].x)

    assert len(set(c_widths)) == 1, "collapsed report should show one width"
    assert len(set(h_widths)) == 3, "healthy report should show three widths"
    # And the collapsed case reports nominal coverage, so coverage alone agrees
    # with the bug rather than exposing it.
    assert set(collapsed.data[0].y) == {0.90}


def test_size_strata_sorted_numerically_not_lexically():
    """'100+' must not sort before '20-99'."""
    report = {"size_stratified_coverage": {"100+": 0.9, "20-99": 0.8, "0-19": 0.7}}
    fig = ec.size_stratified_coverage_chart(report)
    assert list(fig.data[0].x) == ["0-19", "20-99", "100+"]


def test_cross_sectional_charts_build_with_peers(cross_sectional_report):
    built = ec.build_charts(cross_sectional_report)
    assert "rank_ic_series" in built
    assert "quantile_spread" in built


def test_quantile_title_reports_monotonicity(cross_sectional_report):
    fig = ec.quantile_spread(cross_sectional_report)
    assert "monotonic: True" in fig.layout.title.text


def test_cross_sectional_absent_for_a_single_company(healthy_report):
    """One company cannot form a cross-section; None, not an empty axis."""
    assert ec.rank_ic_series(healthy_report) is None
    assert ec.quantile_spread(healthy_report) is None
    assert "cross_sectional" not in (healthy_report or {})


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_unknown_chart_name_raises_with_the_valid_names():
    with pytest.raises(KeyError) as exc:
        ec.build_charts({}, ["not_a_chart"])
    msg = str(exc.value)
    assert "coverage_vs_nominal" in msg, "error must list valid names"


def test_default_charts_are_all_registered():
    for name in ec.DEFAULT_CHARTS:
        assert name in ec.CHART_FUNCTIONS


def test_a_failing_chart_is_skipped_not_fatal(monkeypatch, healthy_report):
    """One bad chart must not blank the page."""

    def boom(_report):
        raise RuntimeError("synthetic failure")

    monkeypatch.setitem(ec.CHART_FUNCTIONS, "coverage_vs_nominal", (boom, "broken"))
    built = ec.build_charts(healthy_report, ["coverage_vs_nominal", "width_by_horizon"])
    assert "coverage_vs_nominal" not in built
    assert "width_by_horizon" in built, "a sibling chart was lost with the failure"


# ---------------------------------------------------------------------------
# rangebreaks (port of Qlib's guess_plotly_rangebreaks)
# ---------------------------------------------------------------------------


def test_rangebreaks_finds_weekend_gaps():
    import pandas as pd

    idx = pd.bdate_range("2026-01-05", periods=8)  # business days: weekdays only
    breaks = ec.rangebreaks(idx)
    assert breaks, "weekend gaps should produce rangebreaks"


def test_rangebreaks_none_for_a_continuous_index():
    """Weekly-aligned dates have no gaps to hide."""
    breaks = ec.rangebreaks(["2026-01-05", "2026-01-12", "2026-01-19", "2026-01-26"])
    assert breaks is None


def test_rangebreaks_survives_a_bad_index():
    assert ec.rangebreaks(None) is None
    assert ec.rangebreaks(["not-a-date"]) is None


# ---------------------------------------------------------------------------
# coverage_vs_nominal_gap (prediction_ledger)
# ---------------------------------------------------------------------------


def test_gap_arithmetic():
    assert pl.coverage_vs_nominal_gap(0.90) == pytest.approx(0.0)
    assert pl.coverage_vs_nominal_gap(0.87) == pytest.approx(0.03)
    assert pl.coverage_vs_nominal_gap(0.71) == pytest.approx(0.19)


def test_gap_is_nan_when_unmeasured_not_zero():
    """0 would read as 'perfectly calibrated' -- the opposite of the truth."""
    assert math.isnan(pl.coverage_vs_nominal_gap(float("nan")))
    assert math.isnan(pl.coverage_vs_nominal_gap(None))


def test_gap_accepts_an_alternative_nominal():
    assert pl.coverage_vs_nominal_gap(0.90, nominal=0.95) == pytest.approx(0.05)


# ---------------------------------------------------------------------------
# snapshot / history (prediction_ledger)
# ---------------------------------------------------------------------------


def test_snapshot_appends_and_does_not_rewrite(tmp_path):
    hist = tmp_path / "history.jsonl"
    pl.snapshot({"generated_at": "a", "n_scored": 0}, hist)
    pl.snapshot({"generated_at": "b", "n_scored": 3}, hist)
    lines = hist.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["generated_at"] == "a"


def test_snapshot_keeps_only_the_trend_fields(tmp_path):
    hist = tmp_path / "h.jsonl"
    pl.snapshot(
        {
            "generated_at": "x",
            "n_scored": 1,
            "overall": {"coverage": 0.9, "huge_blob": "x" * 1000},
            "by_horizon": {"5d": {"coverage": 0.9, "other": 1}},
        },
        hist,
    )
    entry = json.loads(hist.read_text(encoding="utf-8").strip())
    assert "huge_blob" not in entry["overall"]
    assert "other" not in entry["by_horizon"]["5d"]
    assert entry["by_horizon"]["5d"]["coverage"] == 0.9


def test_snapshot_never_raises_on_an_unwritable_path(tmp_path):
    """Measurement must not be able to abort a scoring run."""
    blocked = tmp_path / "a_file"
    blocked.write_text("x", encoding="utf-8")
    # A directory that cannot exist beneath a file: the write fails, we return.
    pl.snapshot({"n_scored": 0}, blocked / "nested" / "h.jsonl")


def test_coverage_history_builds_from_snapshots():
    history = [
        {"generated_at": "2026-01-01", "by_horizon": {"5d": {"coverage": 0.80}}},
        {"generated_at": "2026-01-08", "by_horizon": {"5d": {"coverage": 0.88}}},
    ]
    fig = ec.coverage_history(history)
    assert fig is not None
    assert list(fig.data[0].y) == [0.80, 0.88]


def test_coverage_history_none_without_data():
    assert ec.coverage_history([]) is None
    assert ec.coverage_history([{"generated_at": "x", "by_horizon": {}}]) is None


# ---------------------------------------------------------------------------
# Markdown renderer integration
# ---------------------------------------------------------------------------


def test_markdown_omits_gap_table_without_data():
    md = pl.render_report_markdown(pl.summarise([]))
    assert "Coverage vs nominal" not in md


def test_markdown_includes_gap_when_coverage_exists():
    report = {
        "overall": {},
        "by_horizon": {"5d": {"n_scored": 10, "coverage": 0.87, "mean_width": 0.02}},
    }
    md = pl.render_report_markdown(report)
    assert "Coverage vs nominal (target 0.90)" in md
    assert "0.030" in md, "the gap should be stated numerically"


# ---------------------------------------------------------------------------
# Scoring must compare each variable against its OWN realised series.
#
# Pre-existing bug: score_due attached the share Close to every variable in the
# group, so market_cap (5.696e8) and volume (8.114e4) were both "realised" at
# 35.69 -- AAPL's close. Coverage came out at 0.035 and described the comparison
# rather than the forecasts. These tests pin the dispatch that fixes it.
# ---------------------------------------------------------------------------


def _ohlcv():
    import pandas as pd

    idx = pd.bdate_range("2025-01-01", periods=5)
    return pd.DataFrame(
        {
            "open": [10, 11, 12, 13, 14],
            "high": [11, 12, 13, 14, 15],
            "low": [9, 10, 11, 12, 13],
            "close": [10.5, 11.5, 12.5, 13.5, 14.5],
            "volume": [100, 200, 300, 400, 500],
        },
        index=idx,
    )


@pytest.mark.parametrize("variable", ["close", "open", "high", "low"])
def test_price_variables_map_to_their_own_ohlcv_column(variable):
    from operator1.monitoring.score_runs import _realised_series

    series = _realised_series(_ohlcv(), variable)
    assert series is not None
    # Each must be the column of the same name, not always Close.
    assert list(series)[:2] == list(_ohlcv()[variable])[:2]


def test_return_is_derived_from_close():
    from operator1.monitoring.score_runs import _realised_series

    series = _realised_series(_ohlcv(), "return_1d")
    assert series is not None
    assert len(series) == 4  # pct_change drops the first observation


@pytest.mark.parametrize(
    "variable", ["market_cap", "volume", "current_ratio", "gross_margin", "beta_252d"]
)
def test_non_price_variables_are_not_scored_against_price(variable):
    """The bug in one assertion: these must be unscoreable, not 'realised' at Close."""
    from operator1.monitoring.score_runs import _realised_series

    assert _realised_series(_ohlcv(), variable) is None


def test_unscoreable_variables_get_an_explicit_reason_not_a_silent_skip():
    """Accounting: a variable that cannot be scored must say why.

    Every record must end up either scored or carrying score_skipped_reason --
    never dropped, and never counted as pending forever.
    """
    from operator1.monitoring.prediction_ledger import read_ledger

    rows = read_ledger()
    if not rows:
        pytest.skip("no ledger in this workspace")
    unaccounted = [
        r for r in rows if r.get("realised") is None and not r.get("score_skipped_reason")
    ]
    assert not unaccounted, f"{len(unaccounted)} record(s) neither scored nor explained"


def test_ohlcv_fetch_returns_none_without_yfinance(monkeypatch):
    """A missing dependency must be a clean None, not a crash."""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "yfinance":
            raise ImportError("simulated")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    from operator1.monitoring.score_runs import _fetch_ohlcv

    assert _fetch_ohlcv("AAPL", "2025-01-01", "2025-01-10") is None
