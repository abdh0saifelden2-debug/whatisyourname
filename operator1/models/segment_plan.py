"""Declarative walk-forward window generation, after Qlib's ``RollingGen``.

``run_walk_forward`` walks indices and takes one :class:`~operator1.models.walk_forward.Segments`
per call, so a rolling sweep means calling it repeatedly with hand-built windows.
That works, and it is the right level of complexity for a single evaluation. What
it does not give is an *answerable* question: "which windows did this sweep
evaluate, and could any of them see its own future?" Nothing enumerates them.

Qlib answers that with ``RollingGen`` in ``qlib/workflow/task/gen.py``: it takes a
task template and *generates* a list of tasks, with ``trunc_segments`` cutting
every non-test window at that task's ``test_start`` so a window cannot leak.

We take the concept and not the class. Qlib's generator emits ``qrun`` task dicts
with ``dataset``/``model``/``record`` string keys; we have no such schema. What
transfers is:

* a window is a **value** with named bounds, enumerable before anything runs;
* the **train side is truncated at the test start**, by construction;
* expanding and sliding are **two named strategies**, not a boolean flag.

The last point is deliberate. Qlib models them as ``ROLL_EX`` and ``ROLL_SD``
because they differ in which end moves; a flag would make that difference
invisible at the call site, which is the convention-coupling this module exists
to reduce.

Usage
-----
    plan = ExpandingPlan(test_len=21, step=21)
    for window in plan.windows(index):
        ...  # window.train_end < window.test_start, always
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import pandas as pd

from operator1.errors import LeakageRoot

__all__ = [
    "ExpandingPlan",
    "LeakageError",
    "SegmentPlan",
    "SlidingPlan",
    "Window",
    "assert_no_leakage",
]

_MIN_WINDOWS = 1


class LeakageError(LeakageRoot, ValueError):
    """A generated window could see data from its own test period."""


@dataclass(frozen=True)
class Window:
    """One walk-forward evaluation window, with named bounds.

    ``train_end`` is the last day the model may be fitted on; ``test_start`` is
    the first day it is evaluated on. Their relationship is the whole point:
    ``train_end < test_start``, checked by :func:`assert_no_leakage`.
    """

    train_start: pd.Timestamp
    train_end: pd.Timestamp
    test_start: pd.Timestamp
    test_end: pd.Timestamp
    valid: tuple[pd.Timestamp, pd.Timestamp] | None = None
    index: int = 0

    # These count *observations*, not calendar days. A 662-calendar-day window is
    # ~450 rows, and calling it "662d" overstates the sample by a third -- the
    # same illusion as reporting a row count for an interpolated series.
    def train_days(self, dates: pd.DatetimeIndex) -> int:
        """Number of trading days in the training window."""
        sl = self.train_slice(dates)
        return max(0, sl.stop - sl.start)

    def test_days(self, dates: pd.DatetimeIndex) -> int:
        """Number of trading days in the test window."""
        sl = self.test_slice(dates)
        return max(0, sl.stop - sl.start)

    def train_slice(self, dates: pd.DatetimeIndex) -> slice:
        """Positional slice of *dates* a model may be fitted on for this window.

        Mirrors :meth:`operator1.models.walk_forward.Segments.train_slice`: the
        slice stops at ``train_end`` inclusive, so predicting ``test_start`` may
        use everything known up to ``train_end`` and nothing later.
        """
        start = int(dates.searchsorted(self.train_start, side="left"))
        end = int(dates.searchsorted(self.train_end, side="right"))
        return slice(start, max(start, end))

    def test_slice(self, dates: pd.DatetimeIndex) -> slice:
        """Positional slice of *dates* covered by the test window."""
        start = int(dates.searchsorted(self.test_start, side="left"))
        end = int(dates.searchsorted(self.test_end, side="right"))
        return slice(start, max(start, end))

    def describe(self, dates: pd.DatetimeIndex | None = None) -> str:
        """One-line human description, for logs.

        When *dates* is given the day counts are trading days; otherwise only the
        date bounds are shown, because a calendar-day count would be misleading.
        """
        valid = f", valid {self.valid[0].date()}..{self.valid[1].date()}" if self.valid else ""
        counts = ""
        if dates is not None:
            counts = f" ({self.train_days(dates)}d train, {self.test_days(dates)}d test)"
        return (
            f"#{self.index} train {self.train_start.date()}..{self.train_end.date()}"
            f", test {self.test_start.date()}..{self.test_end.date()}{counts}{valid}"
        )


def assert_no_leakage(windows: list[Window]) -> None:
    """Raise :class:`LeakageError` if any window can see its own test period.

    Enumerated over every window rather than sampled: a generated set is small
    and this is the one invariant that makes a backtest mean anything.
    """
    for window in windows:
        if window.train_end >= window.test_start:
            raise LeakageError(
                f"window #{window.index} leaks: train_end {window.train_end.date()} "
                f">= test_start {window.test_start.date()}"
            )
        if window.train_start > window.train_end:
            raise LeakageError(
                f"window #{window.index} has an inverted train range: "
                f"{window.train_start.date()} > {window.train_end.date()}"
            )
        if window.test_start > window.test_end:
            raise LeakageError(
                f"window #{window.index} has an inverted test range: "
                f"{window.test_start.date()} > {window.test_end.date()}"
            )


class SegmentPlan(ABC):
    """Enumerate the windows a walk-forward evaluation will use.

    Enumerated *before* anything runs, so the set of evaluations is a value a
    caller can inspect, log, or assert against -- rather than an emergent
    consequence of loop bounds.
    """

    #: Trading days in each test block.
    test_len: int

    #: Trading days between consecutive test starts.
    step: int

    @abstractmethod
    def windows(self, dates: pd.DatetimeIndex) -> list[Window]:
        """Return the windows in chronological order."""

    def __call__(self, dates: pd.DatetimeIndex) -> list[Window]:
        return self.windows(dates)

    # ---- shared construction helpers -------------------------------------

    def _anchors(self, dates: pd.DatetimeIndex, count: int) -> list[int]:
        """Positions of the test-block starts, evenly stepped backwards.

        The **last** window ends at the final date, so a sweep anchored on a run
        the user already knows reproduces that run as its final window and adds
        history before it. Anchoring at the front instead would silently change
        what the last window means.
        """
        if len(dates) == 0:
            return []
        last_start = len(dates) - self.test_len
        if last_start < 0:
            return []
        positions: list[int] = []
        pos = last_start
        while pos >= 0 and len(positions) < count:
            positions.append(pos)
            pos -= self.step
        return list(reversed(positions))

    def _window(self, dates: pd.DatetimeIndex, start: int, index: int, train_start: int) -> Window:
        """Build one window from a positional test start and train start."""
        train_start = max(0, train_start)
        # The training side stops one day before the test side opens. This is the
        # truncation Qlib's ``trunc_segments`` performs, and it is why the
        # generator can never produce a leaking window.
        train_end_pos = max(train_start, start - 1)
        return Window(
            train_start=dates[train_start],
            train_end=dates[train_end_pos],
            test_start=dates[start],
            test_end=dates[min(start + self.test_len - 1, len(dates) - 1)],
            index=index,
        )


@dataclass
class ExpandingPlan(SegmentPlan):
    """Train from a fixed start, slide the test block forward.

    This is Qlib's ``ROLL_EX``: the training window grows as the test window
    advances, which is the honest shape for a company whose history compounds.
    """

    test_len: int = 21
    step: int = 21
    count: int = 10
    train_start: pd.Timestamp | None = None
    valid_len: int = 0

    def windows(self, dates: pd.DatetimeIndex) -> list[Window]:
        anchors = self._anchors(dates, self.count)
        start_idx = (
            0
            if self.train_start is None
            else int(dates.searchsorted(self.train_start, side="left"))
        )
        out: list[Window] = []
        for index, start in enumerate(anchors):
            window = self._window(dates, start, index, start_idx)
            out.append(self._with_valid(dates, window))
        assert_no_leakage(out)
        return out

    def _with_valid(self, dates: pd.DatetimeIndex, window: Window) -> Window:
        """Attach a held-out ``valid`` block when one was asked for.

        ``Segments.valid`` already exists but is read only by ``describe()``; a
        plan is the first place that can give it a behavioural consumer. The
        block is carved from the **end** of the training side, so it stays
        strictly before ``test_start``.
        """
        if self.valid_len <= 0:
            return window
        train_positions = dates[window.train_slice(dates)]
        if len(train_positions) <= self.valid_len:
            return window
        valid_start = train_positions[-self.valid_len]
        valid_end = train_positions[-1]
        return Window(
            train_start=window.train_start,
            train_end=window.train_end,
            test_start=window.test_start,
            test_end=window.test_end,
            valid=(valid_start, valid_end),
            index=window.index,
        )


@dataclass
class SlidingPlan(SegmentPlan):
    """Fixed-size training block that slides with the test block.

    This is Qlib's ``ROLL_SD``. Useful when the regime changes and old history
    is more misleading than informative.
    """

    test_len: int = 21
    step: int = 21
    count: int = 10
    train_len: int = 252

    def windows(self, dates: pd.DatetimeIndex) -> list[Window]:
        anchors = self._anchors(dates, self.count)
        out: list[Window] = []
        for index, start in enumerate(anchors):
            # ``train_len`` is in TRADING days. Subtracting it from a position is
            # therefore exact; subtracting calendar days would give a window whose
            # row count drifts with weekends and holidays (measured: 352 vs 354).
            window = self._window(dates, start, index, start - self.train_len)
            out.append(window)
        assert_no_leakage(out)
        return out
