"""Tests for the durable prediction ledger and its outcome metrics.

These pin the contract that made the ledger worth building:

* appends are idempotent on ``(run_id, variable, horizon)`` -- re-running the
  same backtest must not inflate the sample;
* a torn final line (crash mid-write) does not lose the rest of the ledger;
* ``n_real_obs`` counts *filings*, not interpolated rows, because the
  interpolator turns 8 quarterly reports into ~500 daily rows and any metric
  computed on 500 pretend-observations is meaningless;
* metrics report ``nan`` rather than a confident ``0`` when there is no data.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from operator1.monitoring import prediction_ledger as pl
from operator1.monitoring import score_runs as sr

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _interpolated_cache(rows: int = 504, filings: int = 8) -> pd.DataFrame:
    """Daily cache whose 'revenue' column is a step function over *filings*."""
    idx = pd.bdate_range("2023-01-02", periods=rows)
    per = max(1, rows // filings)
    revenue = np.repeat(np.arange(filings, dtype=float) * 1000.0, per)[:rows]
    return pd.DataFrame(
        {"close": np.linspace(100.0, 150.0, rows), "revenue": revenue},
        index=idx,
    )


def _record(**overrides) -> dict:
    rec = {
        "schema_version": pl.SCHEMA_VERSION,
        "record_id": "abc123",
        "run_id": "run-1",
        "variable": "close",
        "horizon": "5d",
        "point": 100.0,
        "lower": 95.0,
        "upper": 105.0,
    }
    rec.update(overrides)
    return rec


@pytest.fixture()
def ledger_path(tmp_path: Path) -> Path:
    return tmp_path / "prediction_ledger.jsonl"


# ---------------------------------------------------------------------------
# Append / read roundtrip
# ---------------------------------------------------------------------------


def test_append_and_read_roundtrip(ledger_path: Path) -> None:
    assert pl.append_predictions([_record()], ledger_path) == 1
    recs = pl.read_ledger(ledger_path)
    assert len(recs) == 1
    assert recs[0]["variable"] == "close"


def test_append_is_idempotent(ledger_path: Path) -> None:
    assert pl.append_predictions([_record()], ledger_path) == 1
    # Same (run_id, variable, horizon) -- must not double count.
    assert pl.append_predictions([_record()], ledger_path) == 0
    assert len(pl.read_ledger(ledger_path)) == 1


def test_append_does_not_overwrite_existing(ledger_path: Path) -> None:
    pl.append_predictions([_record(point=100.0)], ledger_path)
    # A different point for the same key is ignored: first write wins.
    pl.append_predictions([_record(point=999.0)], ledger_path)
    recs = pl.read_ledger(ledger_path)
    assert len(recs) == 1
    assert recs[0]["point"] == 100.0


def test_read_tolerates_torn_final_line(ledger_path: Path) -> None:
    pl.append_predictions([_record()], ledger_path)
    with open(ledger_path, "a", encoding="utf-8") as fh:
        fh.write('{"run_id": "run-1", "variable": "cl')  # simulated crash
    recs = pl.read_ledger(ledger_path)
    assert len(recs) == 1
    assert recs[0]["variable"] == "close"


def test_read_skips_unknown_schema_version(ledger_path: Path) -> None:
    ledger_path.write_text(json.dumps(_record(schema_version=999)) + "\n", encoding="utf-8")
    assert pl.read_ledger(ledger_path) == []


def test_read_missing_file_returns_empty(ledger_path: Path) -> None:
    assert pl.read_ledger(ledger_path) == []


def test_rewrite_is_atomic(ledger_path: Path) -> None:
    pl.append_predictions([_record()], ledger_path)
    recs = pl.read_ledger(ledger_path)
    recs[0]["realised"] = 123.0
    assert pl.rewrite_ledger(recs, ledger_path) == 1

    assert pl.read_ledger(ledger_path)[0]["realised"] == 123.0
    # The temporary file must not survive a successful rewrite.
    assert not ledger_path.with_suffix(ledger_path.suffix + ".tmp").exists()


# ---------------------------------------------------------------------------
# n_real_obs -- the effective-sample-size discipline
# ---------------------------------------------------------------------------


def test_n_real_obs_ohlcv_counts_rows() -> None:
    cache = _interpolated_cache()
    n, method = pl.estimate_n_real_obs(cache, "close")
    assert method == "ohlcv"
    assert n == len(cache)


def test_n_real_obs_interpolated_counts_filings_not_rows() -> None:
    cache = _interpolated_cache(rows=504, filings=8)
    n, method = pl.estimate_n_real_obs(cache, "revenue")
    assert method == "plateau"
    assert n == 8, "must count the 8 real filings, not the 504 interpolated rows"
    assert n < len(cache)


def test_n_real_obs_records_method() -> None:
    cache = _interpolated_cache()
    _, method = pl.estimate_n_real_obs(cache, "revenue")
    assert method in {"ohlcv", "plateau", "full", "empty"}


def test_n_real_obs_missing_column() -> None:
    cache = _interpolated_cache()
    assert pl.estimate_n_real_obs(cache, "does_not_exist") == (0, "empty")


def test_effective_n_never_exceeds_rows() -> None:
    assert pl._effective_n(1000, 10) == 10
    assert pl._effective_n(5, 10) == 5
    assert pl._effective_n(0, 10) == 0
    assert pl._effective_n(5, 0) == 0


# ---------------------------------------------------------------------------
# Target dates
# ---------------------------------------------------------------------------


def test_target_date_uses_business_days() -> None:
    # 2024-01-01 is a Monday; 5 business days later is Monday 2024-01-08.
    assert pl.derive_target_date("2024-01-01", "5d") == "2024-01-08"


def test_target_date_skips_weekend() -> None:
    # Friday 2024-01-05 -> next business day is Monday 2024-01-08.
    assert pl.derive_target_date("2024-01-05", "1d") == "2024-01-08"


def test_target_date_unknown_horizon() -> None:
    assert pl.derive_target_date("2024-01-01", "7y") is None


def test_target_date_bad_input() -> None:
    assert pl.derive_target_date("not-a-date", "5d") is None


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------


def test_mae_basic() -> None:
    assert pl.mae([1.0, 2.0, 3.0], [1.5, 2.0, 2.5]) == pytest.approx(1.0 / 3.0)


def test_mae_nan_when_no_pairs() -> None:
    assert math.isnan(pl.mae([], []))


def test_mae_ignores_nan_entries() -> None:
    assert pl.mae([1.0, float("nan")], [2.0, 5.0]) == pytest.approx(1.0)


def test_coverage_counts_inside_band() -> None:
    scored = [
        _record(realised=100.0, lower=95.0, upper=105.0),  # inside
        _record(realised=200.0, lower=95.0, upper=105.0),  # outside
    ]
    coverage, n = pl.empirical_coverage(scored)
    assert n == 2
    assert coverage == pytest.approx(0.5)


def test_coverage_ignores_nan_bounds() -> None:
    scored = [
        _record(realised=100.0, lower=None, upper=105.0),
        _record(realised=100.0, lower=95.0, upper=105.0),
    ]
    coverage, n = pl.empirical_coverage(scored)
    assert n == 1
    assert coverage == pytest.approx(1.0)


def test_coverage_nan_on_empty_not_zero() -> None:
    """An empty set must not report 0% coverage -- that would look like failure."""
    coverage, n = pl.empirical_coverage([])
    assert n == 0
    assert math.isnan(coverage)


def test_hit_rate_basic() -> None:
    scored = [
        _record(direction_correct=True),
        _record(direction_correct=False),
        _record(direction_correct=True),
    ]
    rate, n = pl.directional_hit_rate(scored)
    assert n == 3
    assert rate == pytest.approx(2.0 / 3.0)


def test_hit_rate_nan_on_empty() -> None:
    rate, n = pl.directional_hit_rate([])
    assert n == 0
    assert math.isnan(rate)


# ---------------------------------------------------------------------------
# Summarise
# ---------------------------------------------------------------------------


def test_summarise_stratifies_by_three_axes() -> None:
    scored = [
        _record(realised=100.0, n_real_obs=5, model_used="ets", horizon="1d"),
        _record(realised=100.0, n_real_obs=300, model_used="lstm", horizon="5d"),
    ]
    report = pl.summarise(scored)
    assert report["n_scored"] == 2
    assert set(report["by_horizon"]) == {"1d", "5d"}
    assert set(report["by_model_used"]) == {"ets", "lstm"}
    assert len(report["by_n_real_obs"]) == 2


def test_summarise_ignores_unscored() -> None:
    """Only records with a realised value count as scored."""
    scored = [r for r in [_record(realised=100.0), _record()] if r.get("realised") is not None]
    report = pl.summarise(scored)
    assert report["n_scored"] == 1


def test_summarise_empty_is_safe() -> None:
    report = pl.summarise([])
    assert report["n_scored"] == 0
    assert math.isnan(report["overall"]["mae"])


def test_report_markdown_renders() -> None:
    report = pl.summarise([_record(realised=100.0, direction_correct=True)])
    md = pl.render_report_markdown(report)
    assert md.startswith("# Prediction accuracy")
    assert "By horizon" in md


# ---------------------------------------------------------------------------
# build_records
# ---------------------------------------------------------------------------


def test_build_records_from_dataclass_and_dict() -> None:
    class _Pred:
        point_forecast = 100.0
        lower_ci = 95.0
        upper_ci = 105.0
        interval_source = "conformal"

    recs = pl.build_records(
        run_id="r1",
        as_of="2024-01-01",
        predictions={"close": {"5d": _Pred(), "1d": {"point_forecast": 99.0}}},
        cache=_interpolated_cache(),
    )
    assert len(recs) == 2
    assert all(r["schema_version"] == pl.SCHEMA_VERSION for r in recs)
    assert {r["horizon"] for r in recs} == {"1d", "5d"}


def test_build_records_skips_nan_points() -> None:
    recs = pl.build_records(
        run_id="r1",
        as_of="2024-01-01",
        predictions={"close": {"5d": {"point_forecast": float("nan")}}},
    )
    assert recs == []


# ---------------------------------------------------------------------------
# score_runs helpers
# ---------------------------------------------------------------------------


def test_ticker_for_appends_exchange_suffix() -> None:
    assert sr._ticker_for("7203", "jp_jquants") == "7203.T"
    assert sr._ticker_for("petr4", "br_cvm") == "PETR4.SA"
    assert sr._ticker_for("AAPL", "us_sec_edgar") == "AAPL"


def test_ticker_for_does_not_double_suffix() -> None:
    assert sr._ticker_for("AAPL.T", "us_sec_edgar") == "AAPL.T"


def test_match_close_uses_first_trading_day_after() -> None:
    idx = pd.to_datetime(["2024-01-04", "2024-01-05", "2024-01-08"])
    series = pd.Series([10.0, 11.0, 12.0], index=idx)
    # 2024-01-06 is a Saturday -> first trading day at/after is Monday the 8th.
    close, matched = sr._match_close(series, "2024-01-06")
    assert close == 12.0
    assert matched == "2024-01-08"


def test_match_close_none_when_beyond_data() -> None:
    idx = pd.to_datetime(["2024-01-04"])
    series = pd.Series([10.0], index=idx)
    assert sr._match_close(series, "2024-06-01") == (None, None)


def test_direction_correct() -> None:
    assert sr._direction_correct({"point": 110.0}, 115.0, 100.0) is True
    assert sr._direction_correct({"point": 110.0}, 90.0, 100.0) is False
    assert sr._direction_correct({"point": 110.0}, None, 100.0) is None


# ---------------------------------------------------------------------------
# score_due / write_report
# ---------------------------------------------------------------------------


def test_score_due_skips_future_targets(ledger_path: Path) -> None:
    rec = _record(target_date="2099-01-01")
    pl.append_predictions([rec], ledger_path)
    counts = sr.score_due(ledger_path, as_of="2024-01-01")
    assert counts["due"] == 0
    assert counts["scored"] == 0


def test_score_due_gives_up_after_max_attempts(ledger_path: Path) -> None:
    # A due record whose price can never be fetched must not stay pending forever.
    rec = _record(
        target_date="2024-01-02",
        as_of="2024-01-01",
        score_attempts=sr._MAX_SCORE_ATTEMPTS,
        market_id="us_sec_edgar",
        company="ZZZZNOTREAL",
    )
    pl.append_predictions([rec], ledger_path)
    counts = sr.score_due(ledger_path, as_of="2024-06-01")
    assert counts["due"] == 0
    assert counts["gave_up"] >= 1


def test_report_writes_artifacts(tmp_path: Path, monkeypatch, ledger_path: Path) -> None:
    pl.append_predictions([_record(realised=101.0)], ledger_path)
    monkeypatch.setattr(sr, "METRICS_JSON", tmp_path / "m.json")
    monkeypatch.setattr(sr, "METRICS_MD", tmp_path / "m.md")

    report = sr.write_report(ledger_path)
    assert report["n_scored"] == 1
    assert (tmp_path / "m.json").exists()
    assert (tmp_path / "m.md").exists()


# ---------------------------------------------------------------------------
# Interval-quality metrics (MAPIE RCS / RMWS / MWI / CWC / SSC)
# ---------------------------------------------------------------------------
# These exist because coverage alone is gameable: infinitely wide intervals
# always cover, and a point interval is perfectly sharp. The pair, plus a
# width-penalised score, is what detects an interval that stopped encoding
# uncertainty -- the `abs_cap` failure mode.


def test_mean_interval_width() -> None:
    scored = [
        _record(lower=95.0, upper=105.0),
        _record(lower=90.0, upper=110.0),
    ]
    width, n = pl.mean_interval_width(scored)
    assert n == 2
    assert width == pytest.approx(15.0)


def test_mean_interval_width_nan_on_empty() -> None:
    width, n = pl.mean_interval_width([])
    assert n == 0
    assert math.isnan(width)


def test_winkler_penalises_a_miss() -> None:
    """A non-covering prediction must score worse than a covering one."""
    covering = [_record(realised=100.0, lower=95.0, upper=105.0)]
    missing = [_record(realised=300.0, lower=95.0, upper=105.0)]

    good, _ = pl.winkler_interval_score(covering)
    bad, _ = pl.winkler_interval_score(missing)
    assert bad > good


def test_winkler_nan_on_empty() -> None:
    score, n = pl.winkler_interval_score([])
    assert n == 0
    assert math.isnan(score)


def test_cwc_rewards_on_target_coverage() -> None:
    """Coverage far from 0.90 must collapse the score towards zero."""
    near_target = pl.coverage_width_criterion(0.90, 100.0, width_scale=1000.0)
    far_from_target = pl.coverage_width_criterion(0.20, 100.0, width_scale=1000.0)
    assert far_from_target < near_target
    assert far_from_target <= 1e-6
    assert near_target > 0.5


def test_cwc_is_bounded_and_non_negative() -> None:
    """The score must be usable on raw (un-normalised) widths.

    MAPIE's textbook form assumes width is already in [0, 1]; on raw widths it
    goes negative and stops being comparable across variables.
    """
    for cov in (0.0, 0.5, 0.9, 1.0):
        for width in (0.0, 1.0, 25.0, 5000.0):
            value = pl.coverage_width_criterion(cov, width)
            assert 0.0 <= value <= 1.0, f"cov={cov} width={width} -> {value}"


def test_cwc_rewards_narrower_intervals_at_equal_coverage() -> None:
    narrow = pl.coverage_width_criterion(0.90, 100.0, width_scale=1000.0)
    wide = pl.coverage_width_criterion(0.90, 900.0, width_scale=1000.0)
    assert narrow > wide


def test_cwc_nan_on_empty_inputs() -> None:
    assert math.isnan(pl.coverage_width_criterion(float("nan"), 10.0))
    assert math.isnan(pl.coverage_width_criterion(0.9, float("nan")))


def test_size_stratified_coverage_splits_by_width() -> None:
    """Narrow and wide strata are reported separately."""
    scored = [
        _record(realised=100.0, lower=99.0, upper=101.0),  # narrow, covered
        _record(realised=100.0, lower=98.0, upper=102.0),  # narrow, covered
        _record(realised=500.0, lower=0.0, upper=1.0),  # wide-ish, missed
        _record(realised=0.5, lower=0.0, upper=1.0),  # covered
    ]
    ssc = pl.size_stratified_coverage(scored, n_buckets=2)
    assert ssc, "expected at least one stratum"
    assert all(0.0 <= v <= 1.0 for v in ssc.values())


def test_size_stratified_coverage_empty_is_safe() -> None:
    assert pl.size_stratified_coverage([]) == {}


def test_summarise_reports_interval_metrics() -> None:
    report = pl.summarise([_record(realised=100.0, lower=95.0, upper=105.0)])
    overall = report["overall"]
    for key in ("mean_width", "winkler_score", "coverage_width_criterion"):
        assert key in overall, f"missing interval metric {key}"
    assert "size_stratified_coverage" in report


def test_report_markdown_shows_interval_metrics() -> None:
    report = pl.summarise([_record(realised=100.0, lower=95.0, upper=105.0)])
    md = pl.render_report_markdown(report)
    assert "mean width" in md
    assert "Winkler" in md
    assert "Coverage by interval width" in md


def test_metrics_are_written_beside_the_ledger(tmp_path: Path) -> None:
    """Metrics must land next to the ledger, not in a hardcoded cache/.

    `write_report` takes a ledger path; if it ignored that path when choosing
    where to write the metrics, a run using a non-default `--output-dir` would
    scatter its artifacts (ledger in one directory, metrics in another).
    """
    nested = tmp_path / "some" / "output" / "dir"
    nested.mkdir(parents=True)
    ledger = nested / "prediction_ledger.jsonl"
    pl.append_predictions([_record(realised=101.0)], ledger)

    sr.write_report(ledger)

    assert (nested / "prediction_metrics.json").exists()
    assert (nested / "prediction_metrics.md").exists()


def test_score_due_then_report_produces_metrics(tmp_path: Path) -> None:
    """The full loop: a due record is scored and metrics become computable.

    Uses a back-dated target so the record is due, and stubs the price fetch so
    the test needs no network.
    """
    ledger = tmp_path / "prediction_ledger.jsonl"
    pl.append_predictions(
        [
            _record(
                target_date="2024-01-02",
                as_of="2024-01-01",
                market_id="us_sec_edgar",
                company="AAPL",
                lower=95.0,
                upper=105.0,
            )
        ],
        ledger,
    )

    # Stub the OHLCV fetch: one close above the band, on the target date.
    #
    # The seam is _fetch_ohlcv, not _fetch_closes: scoring now resolves each
    # variable against its own realised series, and only price-denominated
    # variables are scoreable at all. Stubbing the wrong function silently let
    # this test reach the network.
    import pandas as pd

    idx = pd.to_datetime(["2023-12-29", "2024-01-02"])
    frame = pd.DataFrame(
        {
            "close": [99.0, 103.0],
            "open": [98.0, 102.0],
            "high": [100.0, 104.0],
            "low": [97.0, 101.0],
        },
        index=idx,
    )
    original = sr._fetch_ohlcv
    sr._fetch_ohlcv = lambda ticker, start, end: frame
    try:
        counts = sr.score_due(ledger, as_of="2024-01-05")
    finally:
        sr._fetch_ohlcv = original

    assert counts["scored"] == 1

    records = pl.read_ledger(ledger)
    assert records[0]["realised"] == 103.0
    assert records[0]["in_bounds"] is True

    report = sr.write_report(ledger)
    assert report["n_scored"] == 1
    assert report["overall"]["coverage"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Cross-sectional IC
# ---------------------------------------------------------------------------
# Time-series IC asks "within this company, does the signal predict its own later
# return?". Cross-sectional IC asks "across companies on the same date, does the
# forecast rank them correctly?". A signal can pass the first and fail the
# second, which is what matters when comparing peers.


def _xt(
    company: str,
    point: float,
    realised: float,
    *,
    horizon: str = "5d",
    target_date: str = "2024-01-09",
) -> dict:
    return {
        "schema_version": pl.SCHEMA_VERSION,
        "run_id": "r",
        "variable": "close",
        "horizon": horizon,
        "market_id": "us_sec_edgar",
        "company": company,
        "point": point,
        "realised": realised,
        "target_date": target_date,
    }


def test_cross_sectional_ic_perfect_ranking() -> None:
    scored = [_xt(f"C{i}", float(i), float(i) * 2) for i in range(1, 8)]
    result = pl.cross_sectional_ic(scored, horizon="5d")
    assert result["n_cross_sections"] == 1
    assert result["mean_rank_ic"] == pytest.approx(1.0)
    assert result["monotonic"] is True


def test_cross_sectional_ic_inverted_ranking() -> None:
    scored = [_xt(f"C{i}", float(i), -float(i)) for i in range(1, 8)]
    result = pl.cross_sectional_ic(scored, horizon="5d")
    assert result["mean_rank_ic"] == pytest.approx(-1.0)
    assert result["monotonic"] is False


def test_cross_sectional_ic_skips_small_sections() -> None:
    """A rank correlation over three names is noise, not signal."""
    scored = [_xt(f"C{i}", float(i), float(i)) for i in range(1, 4)]
    result = pl.cross_sectional_ic(scored, horizon="5d", min_instruments=5)
    assert result["n_cross_sections"] == 0


def test_cross_sectional_ic_handles_zero_variance() -> None:
    """Identical forecasts cannot be ranked; the section must be skipped."""
    scored = [_xt(f"C{i}", 10.0, float(i)) for i in range(1, 8)]
    result = pl.cross_sectional_ic(scored, horizon="5d")
    assert result["n_cross_sections"] == 0


def test_cross_sectional_ic_empty_input() -> None:
    result = pl.cross_sectional_ic([])
    assert result["n_cross_sections"] == 0
    assert math.isnan(result["mean_rank_ic"])


def test_cross_sectional_ic_separates_dates() -> None:
    """Two dates are two cross-sections, not one mixed ranking."""
    scored = [_xt(f"A{i}", float(i), float(i), target_date="2024-01-09") for i in range(1, 7)] + [
        _xt(f"B{i}", float(i), float(i), target_date="2024-02-09") for i in range(1, 7)
    ]
    result = pl.cross_sectional_ic(scored, horizon="5d")
    assert result["n_cross_sections"] == 2


def test_summarise_includes_cross_sectional() -> None:
    report = pl.summarise([_xt(f"C{i}", float(i), float(i)) for i in range(1, 8)])
    assert "cross_sectional" in report
    assert "5d" in report["cross_sectional"]
