"""R438: two-hundred-and-thirtieth contract -- `analysis.survival_timeline.
get_mode_at_date` and `analysis.survival_timeline.get_switch_dates`.

`get_mode_at_date(timeline_result, target_date) -> str`: empty timeline ->
"unknown"; missing `survival_mode` column -> "unknown"; `target_date` not in
the timeline index -> "unknown"; otherwise `str(modes.loc[target_date])` (a
numeric mode value is stringified, e.g. 1 -> "1").

`get_switch_dates(timeline_result) -> list[pd.Timestamp]`: empty timeline ->
[]; missing `switch_point` column -> []; otherwise the index dates where
`switch_point == 1` (numpy True == 1 so bool columns select the same rows; NaN
!= 1 so NaN rows are excluded), returned in index order as Timestamps.

Measured and pinned (5-row daily index 2024-01-01..05):

* mode lookup: index[0] -> "normal", index[2] -> "company_only", a missing date
  (2025-01-01) -> "unknown", and an out-of-range date past the end
  (2024-01-06) -> "unknown" (index membership, not range);
* an empty timeline -> "unknown"; a timeline missing the `survival_mode`
  column -> "unknown";
* a numeric `survival_mode` values column -> str() applied (1 -> "1");
* switches on the mixed frame -> the three Timestamps 01-01, 01-03, 01-05 (the
  rows with switch_point == 1);
* an empty timeline -> []; missing `switch_point` column -> [];
* switch_point stored as bool (True/False) selects the same rows (True == 1);
* a NaN switch_point row is excluded (NaN != 1).

**Discriminating cases:** the index-membership lookup (missing date) versus a
range check, the missing-column defaults, the `== 1` semantics (bool/NaN), and
the str() coercion on the mode value.

NOT pinned here: `_extract_switch_list`, `_compute_stability_score`,
`compute_survival_timeline`, `compute_enriched_survival_timeline` and the rest
of the module.
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_timeline import (
    SurvivalTimelineResult,
    get_mode_at_date,
    get_switch_dates,
)
from operator1.contracts import Contract, ContractViolation

_IDX = pd.date_range("2024-01-01", periods=5, freq="D")
_MIXED_TL = pd.DataFrame(
    {
        "survival_mode": ["normal", "normal", "company_only", "company_only", "normal"],
        "switch_point": [1, 0, 1, 0, 1],
    },
    index=_IDX,
)
_bool_tl = pd.DataFrame(
    {
        "survival_mode": ["a", "b", "a"],
        "switch_point": [True, False, True],
    },
    index=_IDX[:3],
)
_nan_tl = pd.DataFrame(
    {
        "survival_mode": ["a", "b", "a"],
        "switch_point": [1, float("nan"), 1],
    },
    index=_IDX[:3],
)
_num_tl = pd.DataFrame(
    {
        "survival_mode": [1, 0, 1, 0, 1],
        "switch_point": [1, 0, 1, 0, 1],
    },
    index=_IDX,
)
_EMPTY = SurvivalTimelineResult(timeline=pd.DataFrame())
_NO_MODE = SurvivalTimelineResult(timeline=pd.DataFrame({"switch_point": [1, 0]}, index=_IDX[:2]))
_NO_SWITCH = SurvivalTimelineResult(
    timeline=pd.DataFrame({"survival_mode": ["normal", "company_only"]}, index=_IDX[:2])
)
_MIXED = SurvivalTimelineResult(timeline=_MIXED_TL)
_BOOL = SurvivalTimelineResult(timeline=_bool_tl)
_NAN = SurvivalTimelineResult(timeline=_nan_tl)
_NUM = SurvivalTimelineResult(timeline=_num_tl)


def _expected_mode(result, target_date: pd.Timestamp) -> str:
    if result.timeline.empty:
        return "unknown"
    if "survival_mode" not in result.timeline.columns:
        return "unknown"
    modes = result.timeline["survival_mode"]
    if target_date in modes.index:
        return str(modes.loc[target_date])
    return "unknown"


def _expected_switches(result) -> list:
    if result.timeline.empty:
        return []
    sp = result.timeline.get("switch_point")
    if sp is None:
        return []
    return list(sp.index[sp == 1])


_MODE_CASES = (
    (_MIXED, _IDX[0]),
    (_MIXED, _IDX[2]),
    (_MIXED, pd.Timestamp("2025-01-01")),
    (_MIXED, pd.Timestamp("2024-01-06")),
    (_EMPTY, _IDX[0]),
    (_NO_MODE, _IDX[0]),
    (_NUM, _IDX[0]),
)
_SWITCH_CASES = (
    (_MIXED,),
    (_EMPTY,),
    (_NO_SWITCH,),
    (_BOOL,),
    (_NAN,),
    (_NUM,),
)

MODE_CONTRACT = Contract(
    name="get_mode_at_date",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_mode(*args),
    cases=_MODE_CASES,
)
SWITCH_CONTRACT = Contract(
    name="get_switch_dates",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_switches(*args),
    cases=_SWITCH_CASES,
)


def test_the_mode_contract_holds():
    assert MODE_CONTRACT.check(get_mode_at_date) == len(_MODE_CASES)


def test_the_mode_lookup_is_index_membership():
    assert get_mode_at_date(_MIXED, _IDX[0]) == "normal"
    assert get_mode_at_date(_MIXED, _IDX[2]) == "company_only"
    assert get_mode_at_date(_MIXED, pd.Timestamp("2025-01-01")) == "unknown"
    assert get_mode_at_date(_MIXED, pd.Timestamp("2024-01-06")) == "unknown"


def test_the_mode_missing_inputs_are_unknown():
    assert get_mode_at_date(_EMPTY, _IDX[0]) == "unknown"
    assert get_mode_at_date(_NO_MODE, _IDX[0]) == "unknown"


def test_the_mode_value_is_stringified():
    assert get_mode_at_date(_NUM, _IDX[0]) == "1"


def test_the_switch_contract_holds():
    assert SWITCH_CONTRACT.check(get_switch_dates) == len(_SWITCH_CASES)


def test_the_switch_dates_reproduce():
    got = get_switch_dates(_MIXED)
    assert got == [_IDX[0], _IDX[2], _IDX[4]]
    assert all(isinstance(d, pd.Timestamp) for d in got)


def test_the_switch_missing_inputs_are_empty():
    assert get_switch_dates(_EMPTY) == []
    assert get_switch_dates(_NO_SWITCH) == []


def test_the_switch_equals_one_semantics():
    # bool True == 1 selects the same rows; NaN != 1 excludes the NaN row.
    assert get_switch_dates(_BOOL) == [_IDX[0], _IDX[2]]
    assert get_switch_dates(_NAN) == [_IDX[0], _IDX[2]]


def test_the_contract_refuses_the_asof_mutation():
    def asof_lookup(result, target_date: pd.Timestamp):
        """Bad: uses asof (nearest prior value) instead of exact index
        membership, so an absent date returns the last mode, not 'unknown'."""
        if result.timeline.empty:
            return "unknown"
        if "survival_mode" not in result.timeline.columns:
            return "unknown"
        modes = result.timeline["survival_mode"]
        val = modes.asof(target_date)
        if pd.isna(val):
            return "unknown"
        return str(val)

    # The real body returns "unknown" for absent dates; asof returns the last mode.
    assert get_mode_at_date(_MIXED, pd.Timestamp("2025-01-01")) == "unknown"
    assert asof_lookup(_MIXED, pd.Timestamp("2025-01-01")) == "normal"
    assert asof_lookup(_MIXED, pd.Timestamp("2025-01-01")) != get_mode_at_date(
        _MIXED, pd.Timestamp("2025-01-01")
    )
    try:
        MODE_CONTRACT.check(asof_lookup)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse implicit nearest-value fill.
        pass
    else:
        raise AssertionError("the clause accepted an asof lookup")


def test_the_contract_refuses_the_truthy_switch_mutation():
    def truthy(result):
        """Bad: selects rows where switch_point is truthy -- includes NaN."""
        if result.timeline.empty:
            return []
        sp = result.timeline.get("switch_point")
        if sp is None:
            return []
        return list(sp.index[sp.fillna(True) != 0])

    assert truthy(_NAN) != get_switch_dates(_NAN)
    try:
        SWITCH_CONTRACT.check(truthy)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse truthy (non == 1) selection.
        pass
    else:
        raise AssertionError("the clause accepted a truthy switch selection")
