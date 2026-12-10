"""`segment_cumsum`: cumulative sum that resets at each segment boundary.

Ported from tf-quant-finance's ``math/segment_ops.segment_cumsum``. Two call
sites used the `cumsum`-as-group-key idiom before this:

    groups = mask.cumsum()
    mask.groupby(groups).cumcount()      # the slow form

Both were correct. The reasons to replace them were (a) the rule "reset at a
boundary" was restated inline at each site and could drift, and (b) the groupby
form allocates one group object per segment.

**A first version of this helper was a Python loop, and it was a regression** --
measured 0.4x the speed of the groupby idiom it replaced at n=5000. It had the
right semantics and the wrong shape: tf-quant's original is a vectorised tensor
op, and the vectorisation is the point. The implementation was rewritten around
the identity *per-segment cumsum = global cumsum − global cumsum before the
segment started*, and re-measured at 4.6x / 2.8x / 1.1x for n = 500 / 5k / 20k.
That sequence is recorded here because "ported a fast primitive" and "wrote a
slow loop with the same name" look identical in a diff.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.features.derived_variables import segment_cumsum

# ---------------------------------------------------------------------------
# Semantics, against tf-quant's own documented example


def test_matches_the_tfquant_documented_example():
    """x=[2,5,1,7,9] one segment -> inclusive [2,7,8,15,24], exclusive [0,2,7,8,15]."""
    x = pd.Series([2.0, 5.0, 1.0, 7.0, 9.0])
    seg = pd.Series([0, 0, 0, 0, 0])
    assert segment_cumsum(x, seg, exclusive=False).tolist() == [2.0, 7.0, 8.0, 15.0, 24.0]
    assert segment_cumsum(x, seg, exclusive=True).tolist() == [0.0, 2.0, 7.0, 8.0, 15.0]


def test_resets_at_each_segment():
    x = pd.Series([1.0, 1.0, 1.0, 1.0, 1.0])
    seg = pd.Series([0, 0, 1, 1, 1])
    assert segment_cumsum(x, seg, exclusive=True).tolist() == [0.0, 1.0, 0.0, 1.0, 2.0]
    assert segment_cumsum(x, seg, exclusive=False).tolist() == [1.0, 2.0, 1.0, 2.0, 3.0]


def test_every_segment_starts_at_zero_when_exclusive():
    x = pd.Series(np.ones(30))
    seg = pd.Series(np.repeat(np.arange(6), 5))
    out = segment_cumsum(x, seg, exclusive=True)
    for start in range(0, 30, 5):
        assert out.iloc[start] == 0.0, f"segment starting at {start} did not reset"


def test_segment_labels_need_not_be_ordered_or_numeric():
    x = pd.Series([1.0, 1.0, 1.0, 1.0])
    seg = pd.Series(["b", "b", "a", "a"])
    assert segment_cumsum(x, seg, exclusive=False).tolist() == [1.0, 2.0, 1.0, 2.0]


def test_accumulates_actual_values_not_just_ones():
    x = pd.Series([10.0, 20.0, 30.0, 40.0])
    seg = pd.Series([0, 0, 1, 1])
    assert segment_cumsum(x, seg, exclusive=False).tolist() == [10.0, 30.0, 30.0, 70.0]


# ---------------------------------------------------------------------------
# Equivalence with the idiom it replaces -- the property that made it safe


def test_equals_groupby_cumcount_for_a_days_since_counter():
    """The exact replacement: `mask.groupby(mask.cumsum()).cumcount()`."""
    rng = np.random.default_rng(0)
    for n in (20, 200, 1000):
        values = pd.Series(np.where(rng.random(n) > 0.7, rng.normal(0, 100, n), 0.0))
        mask = (values.diff().abs() > 1e-9).astype(int)
        groups = mask.cumsum()
        expected = mask.groupby(groups).cumcount()
        got = segment_cumsum(pd.Series(1.0, index=values.index), groups, exclusive=True)
        assert (expected.values == got.values).all(), f"mismatch at n={n}"


def test_a_single_segment_equals_a_plain_cumsum():
    x = pd.Series([3.0, 1.0, 4.0, 1.0, 5.0])
    seg = pd.Series(np.zeros(5, dtype=int))
    assert segment_cumsum(x, seg, exclusive=False).tolist() == np.cumsum(x).tolist()


# ---------------------------------------------------------------------------
# Edges


def test_empty_input_returns_empty():
    out = segment_cumsum(pd.Series([], dtype=float), pd.Series([], dtype=int))
    assert out.empty


def test_single_row_is_handled():
    out = segment_cumsum(pd.Series([7.0]), pd.Series([0]), exclusive=True)
    assert out.tolist() == [0.0]


def test_preserves_the_index():
    idx = pd.date_range("2024-01-01", periods=5)
    out = segment_cumsum(pd.Series(np.ones(5), index=idx), pd.Series(np.zeros(5, dtype=int)))
    assert list(out.index) == list(idx)


@pytest.mark.parametrize("n", [1, 2, 3, 10])
def test_output_length_always_matches_input(n):
    out = segment_cumsum(pd.Series(np.ones(n)), pd.Series(np.arange(n) % 2))
    assert len(out) == n
