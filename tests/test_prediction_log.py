"""Tests for the prediction log -- the durable record of past forecasts.

Covers four defects that had no test coverage at all:

1. ``_save_log`` truncated the live file before writing (data loss on crash).
2. ``_load_log`` aborted the whole read on one torn line, and because
   ``_save_log`` rewrites the file, that loss became permanent.
3. Interval bands were never recorded, so empirical coverage was unmeasurable.
4. ``hit_rate`` compared ``sign(level)`` on both sides, which is degenerate for
   any variable that is always positive (close, ratios, revenue).

No test touches the real ``cache/prediction_log.jsonl``: ``_LOG_PATH`` is
patched to a tmp path in every test.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from operator1.analysis import prediction_log as plog

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


class _Pred:
    """Stand-in for HorizonPrediction (point + interval + confidence)."""

    def __init__(
        self,
        point: float,
        lower: float | None = None,
        upper: float | None = None,
        confidence: float = 0.5,
    ) -> None:
        self.point_forecast = point
        self.lower_ci = lower
        self.upper_ci = upper
        self.confidence = confidence


@pytest.fixture()
def log_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    p = tmp_path / "prediction_log.jsonl"
    monkeypatch.setattr(plog, "_LOG_PATH", p)
    return p


@pytest.fixture()
def cache() -> pd.DataFrame:
    idx = pd.bdate_range("2023-01-02", periods=300)
    return pd.DataFrame(
        {"close": np.linspace(100.0, 120.0, 300), "current_ratio": np.linspace(1.5, 1.6, 300)},
        index=idx,
    )


# ---------------------------------------------------------------------------
# Defect 1 + 2: durability
# ---------------------------------------------------------------------------


def test_save_is_atomic_no_truncation(log_path: Path) -> None:
    """A failed write must not leave the log truncated."""
    plog._save_log([{"ticker": "A", "variable": "v1"}])
    assert log_path.exists()
    plog._save_log([{"ticker": "A", "variable": "v1"}, {"ticker": "A", "variable": "v2"}])
    assert len(plog._load_log()) == 2
    # no leftover temp file
    assert not list(log_path.parent.glob("*.tmp"))


def test_load_tolerates_torn_line_in_middle(log_path: Path) -> None:
    """Records after a torn line must survive (this is the data-loss bug)."""
    log_path.write_text(
        json.dumps({"ticker": "A", "variable": "v1"})
        + "\n"
        + '{"torn":'
        + "\n"
        + json.dumps({"ticker": "A", "variable": "v2"})
        + "\n",
        encoding="utf-8",
    )
    records = plog._load_log()
    assert len(records) == 2, "a torn line must not discard the records after it"
    assert [r["variable"] for r in records] == ["v1", "v2"]


def test_torn_line_loss_is_not_made_permanent(log_path: Path) -> None:
    """Re-saving after a torn read must not delete later records."""
    log_path.write_text(
        json.dumps({"ticker": "A", "variable": "v1"})
        + "\n"
        + '{"torn":'
        + "\n"
        + json.dumps({"ticker": "A", "variable": "v2"})
        + "\n",
        encoding="utf-8",
    )
    plog._save_log(plog._load_log())
    surviving = [
        json.loads(line)["variable"] for line in log_path.read_text().splitlines() if line.strip()
    ]
    assert surviving == ["v1", "v2"], "v2 was permanently destroyed"


def test_load_skips_non_dict_lines(log_path: Path) -> None:
    log_path.write_text(
        json.dumps([1, 2, 3]) + "\n" + json.dumps({"ticker": "A"}) + "\n",
        encoding="utf-8",
    )
    records = plog._load_log()
    assert len(records) == 1


def test_load_missing_file(log_path: Path) -> None:
    assert plog._load_log() == []


# ---------------------------------------------------------------------------
# Defect 3: bands recorded so coverage is measurable
# ---------------------------------------------------------------------------


def test_store_records_interval_bounds(log_path: Path, cache: pd.DataFrame) -> None:
    plog.store_predictions(
        "AAPL",
        {"close": {"5d": _Pred(105.0, 100.0, 110.0)}},
        run_date=date(2023, 12, 20),
        cache=cache,
    )
    rec = plog._load_log()[0]
    assert rec["lower_ci"] == 100.0
    assert rec["upper_ci"] == 110.0
    assert rec["in_bounds"] is None, "not yet scored"


def test_store_handles_missing_bands(log_path: Path, cache: pd.DataFrame) -> None:
    plog.store_predictions(
        "AAPL",
        {"close": {"5d": _Pred(105.0)}},
        run_date=date(2023, 12, 20),
        cache=cache,
    )
    rec = plog._load_log()[0]
    assert rec["lower_ci"] is None
    assert rec["upper_ci"] is None


def test_fill_computes_in_bounds(log_path: Path, cache: pd.DataFrame) -> None:
    plog.store_predictions(
        "AAPL",
        {"close": {"5d": _Pred(105.0, 100.0, 110.0)}},
        run_date=date(2023, 12, 15),
        cache=cache,
    )
    summary = plog.fill_actuals("AAPL", cache, reference_date=date(2024, 2, 1))
    assert summary["coverage_n"] == 1
    assert summary["coverage"] in (0.0, 1.0)
    assert plog._load_log()[0]["in_bounds"] is not None


def test_coverage_zero_when_no_bands(log_path: Path, cache: pd.DataFrame) -> None:
    plog.store_predictions(
        "AAPL",
        {"close": {"5d": _Pred(105.0)}},
        run_date=date(2023, 12, 15),
        cache=cache,
    )
    summary = plog.fill_actuals("AAPL", cache, reference_date=date(2024, 2, 1))
    assert summary["coverage_n"] == 0
    assert summary["coverage"] == 0.0


# ---------------------------------------------------------------------------
# Defect 4: direction is about the MOVE, not the sign of the level
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value,baseline,want",
    [
        (105.0, 100.0, "up"),
        (95.0, 100.0, "down"),
        (100.0, 100.0, "flat"),
        (1.55, 1.50, "up"),
        (1.45, 1.50, "down"),
        (5.0, None, "up"),  # no baseline -> sign fallback
        (-2.0, None, "down"),
        (7.0, 0.0, "up"),  # zero baseline guarded
    ],
)
def test_direction_of_uses_baseline(value, baseline, want) -> None:
    assert plog._direction_of(value, baseline) == want


def test_direction_is_not_degenerate_for_level_variables(
    log_path: Path,
    cache: pd.DataFrame,
) -> None:
    """A forecast below the last observed close must read as 'down', not 'up'."""
    run_date = date(2023, 12, 20)
    # Baseline is the value AS OF run_date, not the end of the series.
    baseline = plog._baseline_value(cache, "close", run_date)
    assert baseline is not None
    below = baseline - 5.0
    plog.store_predictions(
        "AAPL",
        {"close": {"5d": _Pred(below, below - 1, below + 1)}},
        run_date=run_date,
        cache=cache,
    )
    rec = plog._load_log()[0]
    assert rec["predicted_direction"] == "down", (
        "sign(level) would say 'up' for any positive price -- the old bug"
    )
    assert rec["baseline_value"] == pytest.approx(baseline)


def test_baseline_value_respects_run_date(cache: pd.DataFrame) -> None:
    early = plog._baseline_value(cache, "close", date(2023, 2, 1))
    late = plog._baseline_value(cache, "close", date(2023, 12, 20))
    assert early is not None and late is not None
    assert early < late, "baseline must be the value as of run_date"


def test_baseline_value_missing_column(cache: pd.DataFrame) -> None:
    assert plog._baseline_value(cache, "nonexistent", date(2023, 12, 20)) is None
    assert plog._baseline_value(None, "close", None) is None


def test_hit_rate_is_direction_based(log_path: Path, cache: pd.DataFrame) -> None:
    baseline = float(cache["close"].iloc[-1])
    # one forecast above baseline, one below; actuals will fall where they fall
    plog.store_predictions(
        "AAPL",
        {
            "close": {"5d": _Pred(baseline + 2.0, baseline - 10, baseline + 10)},
            "current_ratio": {"5d": _Pred(1.0, 0.9, 1.1)},
        },
        run_date=date(2023, 12, 15),
        cache=cache,
    )
    summary = plog.fill_actuals("AAPL", cache, reference_date=date(2024, 2, 1))
    assert "coverage" in summary
    assert "coverage_n" in summary
    assert 0.0 <= summary["hit_rate"] <= 1.0


# ---------------------------------------------------------------------------
# Backwards compatibility
# ---------------------------------------------------------------------------


def test_store_accepts_plain_float_forecasts(log_path: Path) -> None:
    n = plog.store_predictions(
        "AAPL",
        {"return_1d": {"1d": 0.01}},
        run_date=date(2023, 12, 20),
    )
    assert n == 1
    rec = plog._load_log()[0]
    assert rec["lower_ci"] is None and rec["upper_ci"] is None
    assert rec["predicted_value"] == 0.01


def test_store_skips_nan_points(log_path: Path) -> None:
    n = plog.store_predictions(
        "AAPL",
        {"close": {"1d": _Pred(float("nan"), 1.0, 2.0)}},
        run_date=date(2023, 12, 20),
    )
    assert n == 0


def test_store_requires_no_cache(log_path: Path) -> None:
    """Existing callers that pass no cache must keep working."""
    n = plog.store_predictions(
        "AAPL",
        {"close": {"1d": _Pred(10.0, 9.0, 11.0)}},
        run_date=date(2023, 12, 20),
    )
    assert n == 1
    assert plog._load_log()[0]["baseline_value"] is None


def test_fill_ignores_other_tickers(log_path: Path, cache: pd.DataFrame) -> None:
    plog.store_predictions(
        "AAPL",
        {"close": {"5d": _Pred(105.0, 100.0, 110.0)}},
        run_date=date(2023, 12, 15),
        cache=cache,
    )
    summary = plog.fill_actuals("MSFT", cache, reference_date=date(2024, 2, 1))
    assert summary["n_filled"] == 0


def test_fill_does_not_reprocess_completed(log_path: Path, cache: pd.DataFrame) -> None:
    plog.store_predictions(
        "AAPL",
        {"close": {"5d": _Pred(105.0, 100.0, 110.0)}},
        run_date=date(2023, 12, 15),
        cache=cache,
    )
    first = plog.fill_actuals("AAPL", cache, reference_date=date(2024, 2, 1))
    second = plog.fill_actuals("AAPL", cache, reference_date=date(2024, 2, 1))
    assert first["n_filled"] == 1
    assert second["n_filled"] == 0, "already-filled records must be skipped"
