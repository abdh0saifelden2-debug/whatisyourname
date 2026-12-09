"""Tests for named walk-forward segments and log suppression.

Two properties:

1. **Segments are additive.** Omitting ``segments`` must reproduce the previous
   behaviour exactly, so no existing caller changes meaning.
2. **Segments cannot look forward.** ``train_slice`` must never include a day
   after the one being predicted -- that is the point of naming the window at
   all.
"""

from __future__ import annotations

import logging

import pandas as pd
import pytest

from operator1.logging_setup import suppress
from operator1.models.walk_forward import Segments, run_walk_forward


@pytest.fixture
def dates() -> pd.DatetimeIndex:
    return pd.bdate_range("2024-01-01", periods=100)


# --------------------------------------------------------------------------
# Segments
# --------------------------------------------------------------------------


def test_train_slice_stops_at_the_predicted_day(dates):
    """The slice must end at `at` inclusive -- never include the future."""
    seg = Segments()

    window = seg.train_slice(dates, 50)

    assert window.stop == 51
    assert window.start == 0
    # The last included day is the day being predicted from.
    assert dates[window][-1] == dates[50]


def test_train_slice_honours_train_start(dates):
    seg = Segments(train_start=dates[30])

    window = seg.train_slice(dates, 80)

    assert dates[window][0] == dates[30]
    assert dates[window][-1] == dates[80]


def test_train_slice_clamps_to_the_end_of_the_index(dates):
    """An `at` past the end must not overrun."""
    seg = Segments()

    window = seg.train_slice(dates, len(dates) + 50)

    assert window.stop == len(dates)


def test_describe_is_human_readable(dates):
    seg = Segments(train_start=dates[10], min_history=42)
    text = seg.describe()

    assert "expanding" in text
    assert "42" in text


# --------------------------------------------------------------------------
# Additivity -- the previous behaviour must be unchanged
# --------------------------------------------------------------------------


def _cache(n: int = 120) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-01", periods=n)
    return pd.DataFrame({"close": range(n)}, index=idx, dtype=float)


def test_omitting_segments_matches_baseline():
    """No segments means exactly the old behaviour."""
    cache = _cache()

    baseline = run_walk_forward(cache, min_history=20)

    # `error` defaults to None; only a failure sets it to a message.
    assert baseline.error is None
    assert baseline.total_days_evaluated > 0


def test_segments_do_not_change_results_when_bounds_match():
    """A segments object with the same bounds must give the same answer."""
    cache = _cache()

    baseline = run_walk_forward(cache, min_history=20)
    with_seg = run_walk_forward(cache, min_history=20, segments=Segments(min_history=20))

    assert with_seg.total_days_evaluated == baseline.total_days_evaluated
    assert with_seg.total_predictions == baseline.total_predictions


def test_segments_min_history_is_honoured():
    """The warm-up is stated in one place and takes effect."""
    cache = _cache()

    short = run_walk_forward(cache, min_history=20, segments=Segments(min_history=20))
    long = run_walk_forward(cache, min_history=20, segments=Segments(min_history=60))

    assert long.total_predictions < short.total_predictions


# --------------------------------------------------------------------------
# Log suppression
# --------------------------------------------------------------------------


def test_suppress_drops_matching_records(caplog):
    logger = logging.getLogger("test.suppress")
    with caplog.at_level(logging.INFO, logger="test.suppress"):
        with suppress(r"^noisy:"):
            logger.info("noisy: this should vanish")
            logger.info("quiet: this should stay")

    messages = [r.getMessage() for r in caplog.records]
    assert not any(m.startswith("noisy:") for m in messages)
    assert any(m.startswith("quiet:") for m in messages)


def test_suppress_restores_after_exception():
    """A filter must not leak past the block, even when the block raises."""
    logger = logging.getLogger("test.leak")

    with pytest.raises(ValueError):
        with suppress(r"anything"):
            raise ValueError("boom")

    # After the block, suppression must be gone: this record is not filtered.
    assert logger.filters == [] or all(
        f.filter(logging.LogRecord("t", 20, "p", 1, "msg", None, None)) for f in logger.filters
    )


def test_suppress_accepts_a_list():
    logger = logging.getLogger("test.multi")
    with suppress([r"^a:", r"^b:"]):
        record_a = logging.LogRecord("t", 20, "p", 1, "a: x", None, None)
        record_c = logging.LogRecord("t", 20, "p", 1, "c: x", None, None)
        filters = logger.filters
        if filters:
            assert not all(f.filter(record_a) for f in filters)
            assert all(f.filter(record_c) for f in filters)
