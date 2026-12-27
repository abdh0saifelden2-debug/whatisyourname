"""R439: two-hundred-and-thirty-first contract -- `analysis.survival_timeline.
_extract_switch_list` and `_compute_stability_score`.

`_extract_switch_list(modes, switch_flags) -> list[dict]`: for each index dt
where `switch_flags == 1`, builds `{date, from_mode, to_mode}`. `to_mode =
str(modes.iloc[loc])`; `from_mode = str(modes.iloc[loc - 1])` if `loc > 0`
else **"unknown"** (a first-date switch has no prior mode). `date` is
`str(dt.date())` when dt has a `.date()` method (pandas Timestamp ->
"2024-01-03"), else `str(dt)` (string index -> the string itself). Numeric
mode values are stringified.

`_compute_stability_score(modes, window=21) -> pd.Series`: encodes modes via
`MODE_TO_CODE`, NaN -> -1; for each day t computes the fraction of the LAST
`window` days (including t, `mode_codes.iloc[max(0, i-window+1):i+1]`) whose
code equals the current code. Empty input -> empty float series.

Measured and pinned (6-row index 2024-01-01..06):

* switches on normal/company_only with change flags at idx2, idx4 ->
  `[{'date': '2024-01-03', 'from_mode': 'normal', 'to_mode': 'company_only'},
  {'date': '2024-01-05', 'from_mode': 'company_only', 'to_mode': 'normal'}]`;
* a **first-date switch** -> `{'date': '2024-01-01', 'from_mode': 'unknown',
  'to_mode': 'normal'}`;
* numeric modes [1,1,2,2,1,1] -> same dates with `'from_mode': '1'`,
  `'to_mode': '2'` etc (str coercion);
* empty switch_flags -> [];
* a string index ["a".."f"] -> `{'date': 'c', ...}` / `{'date': 'e', ...}`
  (str(dt) for non-Timestamp);
* stability on [n,n,c,c,n,n] (window 21) -> [1.0, 1.0, 0.3333, 0.5, 0.6,
  0.6667]; window=3 -> [1.0, 1.0, 0.3333, 0.6667, 0.3333, 0.6667];
* constant -> all 1.0; alternating -> [1.0, 0.5, 0.6667, 0.5, 0.6, 0.5];
  empty -> [].

**RECORDED, not defects (unreachable from the real timeline, which only emits
`SURVIVAL_MODES`):** a NUMERIC modes series maps every value to NaN -> -1, so
stability is all 1.0 (any two numeric codes compare equal); DISTINCT unknown
mode strings also collapse to the same -1 code (["weird_a","weird_b"]
would score 1.0 as if the same mode). Both are the fillna(-1) convention;
pinned as discriminating cases, not fixed.

**Discriminating mutations:** the from/to switch extraction (reverse), the
date stringification (str(dt) vs str(dt.date())), the backward-looking
stability window (forward-looking differs), and the fillna(-1) of unknown
modes (no-fill differs on the unknown case).

NOT pinned here: `compute_survival_timeline`, `compute_enriched_survival_
timeline` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.survival_timeline import (
    SURVIVAL_MODES,
    _compute_stability_score,
    _extract_switch_list,
)
from operator1.contracts import Contract, ContractViolation

_IDX = pd.date_range("2024-01-01", periods=6, freq="D")
_MODES = pd.Series(
    ["normal", "normal", "company_only", "company_only", "normal", "normal"],
    index=_IDX,
)
_SW = pd.Series([0, 0, 1, 0, 1, 0], index=_IDX, dtype=int)
_SW_FIRST = pd.Series([1, 0, 0, 0, 0, 0], index=_IDX, dtype=int)
_NUM_MODES = pd.Series([1, 1, 2, 2, 1, 1], index=_IDX, dtype=int)
_SW_EMPTY = pd.Series(dtype=int, index=_IDX)
_SIDX = pd.Index(["a", "b", "c", "d", "e", "f"])
_SMODES = pd.Series(["n", "n", "c", "c", "n", "n"], index=_SIDX)
_SSW = pd.Series([0, 0, 1, 0, 1, 0], index=_SIDX, dtype=int)
_ALT = pd.Series(
    ["normal", "company_only", "normal", "company_only", "normal", "company_only"],
    index=_IDX,
)
_CONST = pd.Series(["normal"] * 6, index=_IDX)
_UNK = pd.Series(
    ["normal", "weird_mode", "normal", "weird_mode", "normal", "weird_mode"],
    index=_IDX,
)
_EMPTY_SERIES = pd.Series(dtype=float, index=pd.DatetimeIndex([]))


def _expected_switches(modes: pd.Series, switch_flags: pd.Series):
    switches = []
    for dt in switch_flags.index[switch_flags == 1]:
        loc = modes.index.get_loc(dt)
        from_mode = str(modes.iloc[loc - 1]) if loc > 0 else "unknown"
        to_mode = str(modes.iloc[loc])
        switches.append(
            {
                "date": str(dt.date()) if hasattr(dt, "date") else str(dt),
                "from_mode": from_mode,
                "to_mode": to_mode,
            }
        )
    return switches


def _expected_stability(modes: pd.Series, window: int = 21):
    if len(modes) == 0:
        return pd.Series(dtype=float)
    mode_codes = modes.map({m: i for i, m in enumerate(SURVIVAL_MODES)}).fillna(-1).astype(int)
    stability = pd.Series(np.nan, index=modes.index, dtype=float)
    for i in range(len(mode_codes)):
        start = max(0, i - window + 1)
        window_slice = mode_codes.iloc[start : i + 1]
        n_same = (window_slice == mode_codes.iloc[i]).sum()
        stability.iloc[i] = n_same / len(window_slice)
    return stability


_SWITCH_CASES = (
    (_MODES, _SW),
    (_MODES, _SW_FIRST),
    (_NUM_MODES, _SW),
    (_MODES, _SW_EMPTY),
    (_SMODES, _SSW),
)
_STABILITY_CASES = (
    (_MODES,),
    (_MODES, 3),
    (_CONST,),
    (_ALT,),
    (_UNK,),
    (_NUM_MODES,),
    (_EMPTY_SERIES,),
    (_EMPTY_SERIES, 5),
)

SWITCH_LIST_CONTRACT = Contract(
    name="_extract_switch_list",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_switches(*args),
    cases=_SWITCH_CASES,
)
STABILITY_CONTRACT = Contract(
    name="_compute_stability_score",
    requires=None,
    ensures=lambda args, _kwargs, result: result.equals(_expected_stability(*args)),
    cases=_STABILITY_CASES,
)


def test_the_switch_list_contract_holds():
    assert SWITCH_LIST_CONTRACT.check(_extract_switch_list) == len(_SWITCH_CASES)


def test_the_switch_list_reproduces():
    got = _extract_switch_list(_MODES, _SW)
    assert got == [
        {"date": "2024-01-03", "from_mode": "normal", "to_mode": "company_only"},
        {"date": "2024-01-05", "from_mode": "company_only", "to_mode": "normal"},
    ]


def test_the_first_date_switch_from_is_unknown():
    got = _extract_switch_list(_MODES, _SW_FIRST)
    assert got == [{"date": "2024-01-01", "from_mode": "unknown", "to_mode": "normal"}]


def test_the_numeric_modes_are_stringified():
    got = _extract_switch_list(_NUM_MODES, _SW)
    assert got[0] == {"date": "2024-01-03", "from_mode": "1", "to_mode": "2"}
    assert got[1] == {"date": "2024-01-05", "from_mode": "2", "to_mode": "1"}


def test_the_empty_and_string_index_cases():
    assert _extract_switch_list(_MODES, _SW_EMPTY) == []
    got = _extract_switch_list(_SMODES, _SSW)
    assert got == [
        {"date": "c", "from_mode": "n", "to_mode": "c"},
        {"date": "e", "from_mode": "c", "to_mode": "n"},
    ]


def test_the_stability_contract_holds():
    assert STABILITY_CONTRACT.check(_compute_stability_score) == len(_STABILITY_CASES)


def test_the_stability_fractions_reproduce():
    got = _compute_stability_score(_MODES)
    assert got.tolist() == [1.0, 1.0, 1 / 3, 0.5, 0.6, 2 / 3]
    w3 = _compute_stability_score(_MODES, 3)
    assert w3.tolist() == [1.0, 1.0, 1 / 3, 2 / 3, 1 / 3, 2 / 3]


def test_the_stability_const_alt_empty():
    assert _compute_stability_score(_CONST).tolist() == [1.0] * 6
    assert _compute_stability_score(_ALT).tolist() == [1.0, 0.5, 2 / 3, 0.5, 0.6, 0.5]
    assert _compute_stability_score(_EMPTY_SERIES).tolist() == []


def test_the_unknown_modes_collapse_to_minus_one():
    # RECORDED: distinct unknown modes both encode to -1 and compare equal.
    assert _compute_stability_score(_UNK).tolist() == [
        1.0,
        0.5,
        2 / 3,
        0.5,
        0.6,
        0.5,
    ]
    # A numeric modes series also all maps to -1 -> all 1.0.
    assert _compute_stability_score(_NUM_MODES).tolist() == [1.0] * 6


def test_the_contract_refuses_the_reversed_from_to_mutation():
    def reversed_sw(modes: pd.Series, switch_flags: pd.Series):
        """Bad: swaps from_mode and to_mode."""
        switches = []
        for dt in switch_flags.index[switch_flags == 1]:
            loc = modes.index.get_loc(dt)
            from_mode = str(modes.iloc[loc]) if loc > 0 else "unknown"
            to_mode = str(modes.iloc[loc - 1])
            switches.append(
                {
                    "date": str(dt.date()) if hasattr(dt, "date") else str(dt),
                    "from_mode": from_mode,
                    "to_mode": to_mode,
                }
            )
        return switches

    assert reversed_sw(_MODES, _SW) != _extract_switch_list(_MODES, _SW)
    try:
        SWITCH_LIST_CONTRACT.check(reversed_sw)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a reversed from/to extraction.
        pass
    else:
        raise AssertionError("the clause accepted a reversed from/to extraction")


def test_the_contract_refuses_the_raw_timestamp_date_mutation():
    def raw_date(modes: pd.Series, switch_flags: pd.Series):
        """Bad: uses str(dt) instead of str(dt.date()) for Timestamps."""
        switches = []
        for dt in switch_flags.index[switch_flags == 1]:
            loc = modes.index.get_loc(dt)
            from_mode = str(modes.iloc[loc - 1]) if loc > 0 else "unknown"
            switches.append(
                {
                    "date": str(dt),
                    "from_mode": from_mode,
                    "to_mode": str(modes.iloc[loc]),
                }
            )
        return switches

    assert raw_date(_MODES, _SW)[0]["date"] == "2024-01-03 00:00:00"
    assert raw_date(_MODES, _SW)[0]["date"] != _extract_switch_list(_MODES, _SW)[0]["date"]
    try:
        SWITCH_LIST_CONTRACT.check(raw_date)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the raw Timestamp date.
        pass
    else:
        raise AssertionError("the clause accepted a raw Timestamp date")


def test_the_contract_refuses_the_forward_window_mutation():
    def forward_window(modes: pd.Series, window: int = 21):
        """Bad: uses a FORWARD-looking window (i+1..i+window) instead of the
        last-window-slice (backward)."""
        if len(modes) == 0:
            return pd.Series(dtype=float)
        mode_codes = modes.map({m: i for i, m in enumerate(SURVIVAL_MODES)}).fillna(-1).astype(int)
        stability = pd.Series(np.nan, index=modes.index, dtype=float)
        for i in range(len(mode_codes)):
            end = min(len(mode_codes), i + window + 1)
            window_slice = mode_codes.iloc[i:end]
            n_same = (window_slice == mode_codes.iloc[i]).sum()
            stability.iloc[i] = n_same / len(window_slice)
        return stability

    assert not forward_window(_MODES, 3).equals(_compute_stability_score(_MODES, 3))
    assert forward_window(_MODES, 3).iloc[3] != _compute_stability_score(_MODES, 3).iloc[3]
    try:
        STABILITY_CONTRACT.check(forward_window)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a forward-looking window.
        pass
    else:
        raise AssertionError("the clause accepted a forward-looking window")


def test_the_contract_refuses_the_no_fill_mutation():
    def no_fill(modes: pd.Series, window: int = 21):
        """Bad: no fillna(-1) -- unknown modes become NaN and break the equality."""
        if len(modes) == 0:
            return pd.Series(dtype=float)
        mode_codes = modes.map({m: i for i, m in enumerate(SURVIVAL_MODES)}).astype(float)
        stability = pd.Series(np.nan, index=modes.index, dtype=float)
        for i in range(len(mode_codes)):
            start = max(0, i - window + 1)
            window_slice = mode_codes.iloc[start : i + 1]
            n_same = (window_slice == mode_codes.iloc[i]).sum()
            stability.iloc[i] = n_same / len(window_slice)
        return stability

    # On a clean SURVIVAL_MODES series the fill has no effect; on unknown it does.
    assert no_fill(_UNK).iloc[1] != _compute_stability_score(_UNK).iloc[1]
    assert not no_fill(_UNK).equals(_compute_stability_score(_UNK))
    try:
        STABILITY_CONTRACT.check(no_fill)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the fillna(-1) convention change.
        pass
    else:
        raise AssertionError("the clause accepted a no-fill stability body")
