"""R401: hundred-and-eighty-eighth contract -- `models.regime_detector._add_empty_regime_columns`,
the fallback that gives the cache the five regime columns when detection cannot run.

The docstring is one line: "Add empty regime columns when detection cannot run." The body
writes six columns plus one probability column per regime:

    regime_hmm          NaN
    regime_gmm          NaN
    regime_label        NaN
    structural_break    0
    breakpoint_method   ""
    regime_hmm_prob_<r> NaN   for r in range(n_regimes)

Measured and pinned: the five fixed columns appear with exactly those names; **the three
regime columns are NaN (all-NaN, not 0, not "" and not "unknown")**; **`structural_break`
is the integer 0** so a downstream `== 1` test reads False; **`breakpoint_method` is the
empty string**; exactly `n_regimes` probability columns appear, **named `regime_hmm_prob_0`
.. `regime_hmm_prob_{n-1}` in that order** appended after the fixed five; an existing
unrelated column is untouched (the frame is modified in place and the function returns
`None`); and `n_regimes=0` adds **no** probability column at all.

**The discriminating case is the NaN-versus-zero choice on the regime columns.** A body
that filled `regime_hmm = 0` publishes regime 0 on every day of a **failed** detection --
the same "silence reads as data" class as the R396 asset-quality fix, and every
regime-conditioned weight would then condition on a regime the model never found. The
clause pins all three as NaN.

**The second discriminating case is the probability column count.** A body that always added
four probability columns (the default regime count) gives the right shape for an n=4 run and
leaves the n=0 case wrong -- one column per `range(n_regimes)` is what the clause pins, and
the n=0 case measures that the range is genuinely empty.

**The third discriminating case is `structural_break = 0` / `breakpoint_method = ""`.** A
body leaving them NaN would make a downstream `structural_break == 1` comparison raise on the
float dtype (or read neither True nor False), where the empty fallback is documented to say
"no break by this method". The clause pins both.

NOT pinned here: `detect_regimes_and_breaks` (which calls this on its failure path),
`RegimeDetector`, `compute_online_change_scores`, `compute_distribution_drift` and
`run_early_regime_detection`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models.regime_detector import _add_empty_regime_columns

_FIXED = ("regime_hmm", "regime_gmm", "regime_label", "structural_break", "breakpoint_method")


def _ensures_empty_columns(args, _kwargs, result) -> bool:
    cache, n_regimes = args[0], args[1]
    if result is not None:
        return False
    cols = list(cache.columns)
    # THE RULE: the five fixed columns are present
    for name in _FIXED:
        if name not in cols:
            return False
    # THE RULE: the three regime columns are NaN -- never 0 and never a placeholder string
    for name in ("regime_hmm", "regime_gmm", "regime_label"):
        if not cache[name].isna().all():
            return False
    # THE RULE: no break, and the method says so
    if not (cache["structural_break"] == 0).all():
        return False
    if not (cache["breakpoint_method"] == "").all():
        return False
    # THE RULE: exactly one probability column per regime, named _0.._{n-1}, all NaN
    prob_cols = [c for c in cols if c.startswith("regime_hmm_prob_")]
    expected = [f"regime_hmm_prob_{r}" for r in range(n_regimes)]
    if sorted(prob_cols) != sorted(expected):
        return False
    return all(cache[c].isna().all() for c in prob_cols)


_EMPTY_CASES = (
    (pd.DataFrame({"x": [1, 2, 3]}), 4),
    (pd.DataFrame({"x": [1, 2, 3]}), 0),
    (pd.DataFrame({"x": [1, 2, 3]}), 1),
    (pd.DataFrame({"x": [1]}), 2),
)

EMPTY_COLUMNS_CONTRACT = Contract(
    name="_add_empty_regime_columns",
    requires=None,
    ensures=_ensures_empty_columns,
    cases=_EMPTY_CASES,
)


def test_the_empty_columns_contract_holds():
    assert EMPTY_COLUMNS_CONTRACT.check(_add_empty_regime_columns) == len(_EMPTY_CASES)


def test_the_fallback_adds_the_five_columns_and_one_probability_per_regime():
    frame = pd.DataFrame({"x": [1, 2, 3]})
    assert _add_empty_regime_columns(frame, 4) is None
    assert list(frame.columns) == [
        "x",
        "regime_hmm",
        "regime_gmm",
        "regime_label",
        "structural_break",
        "breakpoint_method",
        "regime_hmm_prob_0",
        "regime_hmm_prob_1",
        "regime_hmm_prob_2",
        "regime_hmm_prob_3",
    ]
    assert frame["x"].tolist() == [1, 2, 3], "the caller's own column is untouched"


def test_a_failed_detection_publishes_nan_not_regime_zero():
    """The discriminating rule: a failed detection must not claim regime 0."""
    frame = pd.DataFrame({"x": [1, 2, 3]})
    _add_empty_regime_columns(frame, 4)
    for name in ("regime_hmm", "regime_gmm", "regime_label"):
        assert frame[name].isna().all(), name
    assert frame["structural_break"].tolist() == [0, 0, 0]
    assert frame["breakpoint_method"].tolist() == ["", "", ""]
    for r in range(4):
        assert frame[f"regime_hmm_prob_{r}"].isna().all()


def test_zero_regimes_adds_no_probability_column():
    frame = pd.DataFrame({"x": [1]})
    _add_empty_regime_columns(frame, 0)
    assert not [c for c in frame.columns if c.startswith("regime_hmm_prob_")]
    assert list(frame.columns) == ["x", *_FIXED]


def test_one_regime_adds_exactly_one_probability_column():
    frame = pd.DataFrame({"x": [1]})
    _add_empty_regime_columns(frame, 1)
    assert [c for c in frame.columns if c.startswith("regime_hmm_prob_")] == ["regime_hmm_prob_0"]


def test_the_contract_refuses_a_zero_filled_regime_column():
    def zero_filled(cache: pd.DataFrame, n_regimes: int) -> None:
        """The broken shape: a failed detection claims regime 0 on every day."""
        cache["regime_hmm"] = 0
        cache["regime_gmm"] = np.nan
        cache["regime_label"] = np.nan
        cache["structural_break"] = 0
        cache["breakpoint_method"] = ""
        for r in range(n_regimes):
            cache[f"regime_hmm_prob_{r}"] = np.nan

    frame = pd.DataFrame({"x": [1, 2, 3]})
    zero_filled(frame, 4)
    assert frame["regime_hmm"].tolist() == [0, 0, 0]
    try:
        EMPTY_COLUMNS_CONTRACT.check(zero_filled)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the zero-filled regime column.
        pass
    else:
        raise AssertionError("the clause accepted a zero-filled regime column")


def test_the_contract_refuses_a_fixed_probability_count():
    def always_four(cache: pd.DataFrame, n_regimes: int) -> None:
        """The broken shape: four probability columns whatever n_regimes says."""
        cache["regime_hmm"] = np.nan
        cache["regime_gmm"] = np.nan
        cache["regime_label"] = np.nan
        cache["structural_break"] = 0
        cache["breakpoint_method"] = ""
        for r in range(4):
            cache[f"regime_hmm_prob_{r}"] = np.nan

    frame = pd.DataFrame({"x": [1]})
    always_four(frame, 0)
    assert len([c for c in frame.columns if c.startswith("regime_hmm_prob_")]) == 4
    try:
        EMPTY_COLUMNS_CONTRACT.check(always_four)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the count that ignores n_regimes.
        pass
    else:
        raise AssertionError("the clause accepted four probability columns for n_regimes=0")


def test_the_contract_refuses_a_nan_structural_break():
    def nan_break(cache: pd.DataFrame, n_regimes: int) -> None:
        """The broken shape: the break flag left as a float NaN."""
        cache["regime_hmm"] = np.nan
        cache["regime_gmm"] = np.nan
        cache["regime_label"] = np.nan
        cache["structural_break"] = np.nan
        cache["breakpoint_method"] = ""
        for r in range(n_regimes):
            cache[f"regime_hmm_prob_{r}"] = np.nan

    frame = pd.DataFrame({"x": [1]})
    nan_break(frame, 2)
    assert frame["structural_break"].isna().all()
    try:
        EMPTY_COLUMNS_CONTRACT.check(nan_break)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a NaN break flag.
        pass
    else:
        raise AssertionError("the clause accepted a NaN structural_break")
