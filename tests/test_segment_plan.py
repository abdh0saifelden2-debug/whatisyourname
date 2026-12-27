"""Generated walk-forward windows must be enumerable, honest, and leak-free.

The gap this closes: ``run_walk_forward`` takes one ``Segments`` per call, so
nothing enumerated the set of windows a sweep used, and nothing could assert that
a window does not see its own test period. Qlib's ``RollingGen`` answers this by
*generating* windows with ``trunc_segments`` cutting every non-test window at its
``test_start``.

These tests pin the transferable part of that idea:

* every generated window satisfies ``train_end < test_start`` -- enumerated over
  the whole set, not sampled;
* **trading days**, not calendar days, are counted: a 662-calendar-day window is
  ~450 rows, and calling it "662d" overstates the sample by a third;
* the two strategies differ in which end moves, and each is stable in the way its
  name promises;
* the last window ends at the final date, so a sweep anchored on a known run
  reproduces that run rather than silently shifting it.
"""

from __future__ import annotations

import itertools

import pandas as pd
import pytest

from operator1.models.segment_plan import (
    ExpandingPlan,
    LeakageError,
    SlidingPlan,
    Window,
    assert_no_leakage,
)


@pytest.fixture()
def dates() -> pd.DatetimeIndex:
    return pd.bdate_range("2022-01-03", periods=600)


# ---------------------------------------------------------------------------
# The invariant this module exists for
# ---------------------------------------------------------------------------


def test_no_window_ever_sees_its_own_test_period(dates: pd.DatetimeIndex) -> None:
    """Enumerated over every window, both strategies, several sizes."""
    for plan in (
        ExpandingPlan(test_len=21, step=21, count=10),
        SlidingPlan(test_len=21, step=21, count=10, train_len=252),
        ExpandingPlan(test_len=5, step=5, count=20),
        SlidingPlan(test_len=63, step=63, count=4, train_len=200),
    ):
        windows = plan.windows(dates)
        assert windows, "plan produced no windows"
        for window in windows:
            assert window.train_end < window.test_start, window.describe(dates)
        assert_no_leakage(windows)


def test_leakage_check_actually_fires() -> None:
    """Negative control: a deliberately leaking window must be rejected."""
    ts = pd.Timestamp("2024-01-01")
    bad = Window(
        train_start=pd.Timestamp("2023-01-01"),
        train_end=ts,  # same day as the test start
        test_start=ts,
        test_end=pd.Timestamp("2024-02-01"),
        index=0,
    )
    with pytest.raises(LeakageError):
        assert_no_leakage([bad])


def test_leakage_check_rejects_inverted_ranges() -> None:
    inverted_train = Window(
        train_start=pd.Timestamp("2024-05-01"),
        train_end=pd.Timestamp("2024-01-01"),
        test_start=pd.Timestamp("2024-06-01"),
        test_end=pd.Timestamp("2024-07-01"),
    )
    with pytest.raises(LeakageError):
        assert_no_leakage([inverted_train])

    inverted_test = Window(
        train_start=pd.Timestamp("2024-01-01"),
        train_end=pd.Timestamp("2024-02-01"),
        test_start=pd.Timestamp("2024-07-01"),
        test_end=pd.Timestamp("2024-06-01"),
    )
    with pytest.raises(LeakageError):
        assert_no_leakage([inverted_test])


# ---------------------------------------------------------------------------
# Day counts are trading days, not calendar days
# ---------------------------------------------------------------------------


def test_day_counts_are_trading_days(dates: pd.DatetimeIndex) -> None:
    """A 21-trading-day test window must report 21, not ~29 calendar days."""
    windows = ExpandingPlan(test_len=21, step=21, count=3).windows(dates)
    for window in windows:
        assert window.test_days(dates) == 21, window.describe(dates)


def test_train_count_is_trading_days_for_sliding(dates: pd.DatetimeIndex) -> None:
    windows = SlidingPlan(test_len=21, step=21, count=5, train_len=252).windows(dates)
    for window in windows:
        assert window.train_days(dates) == 252, window.describe(dates)


# ---------------------------------------------------------------------------
# The two strategies differ in which end moves
# ---------------------------------------------------------------------------


def test_expanding_keeps_the_train_start_and_grows(dates: pd.DatetimeIndex) -> None:
    windows = ExpandingPlan(test_len=21, step=21, count=5).windows(dates)

    assert len({w.train_start for w in windows}) == 1, "expanding start must not move"
    counts = [w.train_days(dates) for w in windows]
    assert counts == sorted(counts), "the train window must grow, never shrink"
    assert counts[-1] > counts[0]


def test_sliding_keeps_the_train_length_and_moves(dates: pd.DatetimeIndex) -> None:
    windows = SlidingPlan(test_len=21, step=21, count=5, train_len=252).windows(dates)

    assert len({w.train_days(dates) for w in windows}) == 1, "sliding length must be fixed"
    starts = [w.train_start for w in windows]
    assert starts == sorted(starts) and len(set(starts)) == len(starts), "the window must move"


# ---------------------------------------------------------------------------
# Anchoring
# ---------------------------------------------------------------------------


def test_last_window_ends_at_the_final_date(dates: pd.DatetimeIndex) -> None:
    """A sweep anchored on a known run reproduces it as the last window.

    Anchoring at the front instead would silently shift what the final window
    means relative to the run the user already knows.
    """
    for plan in (
        ExpandingPlan(test_len=21, step=21, count=6),
        SlidingPlan(test_len=21, step=21, count=6, train_len=252),
    ):
        windows = plan.windows(dates)
        assert windows[-1].test_end == dates[-1]


def test_windows_are_chronological_and_non_overlapping(dates: pd.DatetimeIndex) -> None:
    windows = ExpandingPlan(test_len=21, step=21, count=6).windows(dates)
    starts = [w.test_start for w in windows]
    assert starts == sorted(starts)
    for previous, following in itertools.pairwise(windows):
        assert previous.test_end < following.test_start


def test_requesting_more_windows_than_history_allows_is_safe(dates: pd.DatetimeIndex) -> None:
    """Asking for 500 windows from 600 days must return what fits, not raise."""
    windows = ExpandingPlan(test_len=252, step=252, count=500).windows(dates)
    assert 0 < len(windows) <= 3
    assert_no_leakage(windows)


def test_tiny_index_yields_no_windows(dates: pd.DatetimeIndex) -> None:
    small = dates[:10]
    assert ExpandingPlan(test_len=21, step=21, count=5).windows(small) == []
    assert SlidingPlan(test_len=21, step=21, count=5, train_len=60).windows(small) == []


def test_empty_index_is_safe() -> None:
    empty = pd.DatetimeIndex([])
    assert ExpandingPlan().windows(empty) == []


# ---------------------------------------------------------------------------
# The valid block gets a behavioural consumer (it had none: read only by describe)
# ---------------------------------------------------------------------------


def test_valid_block_is_carved_and_stays_before_test(dates: pd.DatetimeIndex) -> None:
    windows = ExpandingPlan(test_len=21, step=21, count=3, valid_len=10).windows(dates)
    assert all(w.valid is not None for w in windows)
    for window in windows:
        valid_start, valid_end = window.valid
        assert valid_end < window.test_start, "the held-out block must precede the test"
        assert valid_start >= window.train_start
    assert_no_leakage(windows)


def test_no_valid_block_unless_requested(dates: pd.DatetimeIndex) -> None:
    windows = ExpandingPlan(test_len=21, step=21, count=3).windows(dates)
    assert all(w.valid is None for w in windows)


# ---------------------------------------------------------------------------
# Slices agree with the window bounds -- the integration point with run_walk_forward
# ---------------------------------------------------------------------------


def test_slices_match_the_declared_bounds(dates: pd.DatetimeIndex) -> None:
    window = ExpandingPlan(test_len=21, step=21, count=3).windows(dates)[1]

    train = dates[window.train_slice(dates)]
    test = dates[window.test_slice(dates)]

    assert train[0] == window.train_start
    assert train[-1] == window.train_end
    assert test[0] == window.test_start
    assert test[-1] == window.test_end
    assert len(test) == 21
    assert train[-1] < test[0], "the slices must not touch"


def test_train_slice_never_reaches_the_test_window(dates: pd.DatetimeIndex) -> None:
    """The PIT guarantee, expressed positionally: train stops before test starts."""
    for window in SlidingPlan(test_len=21, step=21, count=5, train_len=252).windows(dates):
        train = window.train_slice(dates)
        test = window.test_slice(dates)
        assert train.stop <= test.start
