"""R467: two-hundred-and-fifty-ninth contract -- `operator1.features.
peer_ranking._rank_label` and `_compute_daily_percentile`.

`_rank_label(rank)`: NaN -> **"Unknown"**; else the first `_RANK_LABELS`
threshold with `rank < threshold` -- (20, "Laggard"), (40, "Below Average"),
(60, "Average"), (80, "Above Average"), (100.1, "Leader"); **strict `<`**, so
20.0 is "Below Average" and 80.0 is "Leader".

`_compute_daily_percentile(target, peers, invert=False)`: no peers -> all NaN;
otherwise a matrix of target + peers, per row `row = matrix.loc[idx].dropna()`:
skip when `len(row) < 2` (target + at least one peer required) or the target
value is NaN; **higher-is-better** -> `sum(all_vals <= target) / n * 100`;
**invert** -> `sum(all_vals >= target) / n * 100`.

Measured and pinned:

* labels: 0.0 and 19.9 -> Laggard; **20.0 -> Below Average**; 40.0 -> Average;
  60.0 -> Above Average; **80.0 -> Leader**; 100.0 -> Leader; NaN -> Unknown;
* target [10, 20, NaN, 30] with peers [5, 25, 10, 30] and [15, 15, 20, NaN] ->
  normal **[66.667, 66.667, 50.0, 100.0]** (row 2's target NaN still scores: the
  dropna row carries the two peers) and invert **[66.667, 66.667, 100.0,
  100.0]**;
* no peers -> all NaN; a single peer [10, 20] vs [5, 25] -> **[100.0, 50.0]**;
  an all-NaN target -> all NaN.

**Discriminating cases:** the strict-label boundaries (20.0, 80.0), the invert
direction, the `< 2` skip rule and the median 50.0 case.

NOT pinned here: `compute_peer_ranking` (the frame wrapper).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.peer_ranking import _compute_daily_percentile, _rank_label

_IDX = pd.RangeIndex(4)
_TARGET = pd.Series([10.0, 20.0, np.nan, 30.0], index=_IDX)
_PEERS = [
    pd.Series([5.0, 25.0, 10.0, 30.0], index=_IDX),
    pd.Series([15.0, 15.0, 20.0, np.nan], index=_IDX),
]
_T2 = pd.Series([10.0, 20.0], index=pd.RangeIndex(2))
_P2 = [pd.Series([5.0, 25.0], index=pd.RangeIndex(2))]
_ALLNAN = pd.Series([np.nan, np.nan])

_LABELS = {
    0.0: "Laggard",
    19.9: "Laggard",
    20.0: "Below Average",
    40.0: "Average",
    60.0: "Above Average",
    80.0: "Leader",
    100.0: "Leader",
}

_PCT_EXPECTED = {
    "normal": [66.66666666666666, 66.66666666666666, 50.0, 100.0],
    "invert": [66.66666666666666, 66.66666666666666, 100.0, 100.0],
    "single": [100.0, 50.0],
}

_LABEL_CONTRACT = Contract(
    name="_rank_label",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == "Unknown" if np.isnan(args[0]) else result == _LABELS[args[0]]
    ),
    cases=(*tuple((k,) for k in _LABELS), (float("nan"),)),
)


def _pct_expected(target, peers, invert=False) -> list[float]:
    if not peers:
        return [float("nan")] * len(target)
    if target is _TARGET:
        return _PCT_EXPECTED["invert" if invert else "normal"]
    if target is _T2:
        return _PCT_EXPECTED["single"]
    return [float("nan")] * len(target)


def _close(a, b) -> bool:
    if len(a) != len(b):
        return False
    for x, y in zip(a, b, strict=False):
        if pd.isna(x) and pd.isna(y):
            continue
        if pd.isna(x) or pd.isna(y) or abs(float(x) - float(y)) > 1e-9:
            return False
    return True


_PCT_CONTRACT = Contract(
    name="_compute_daily_percentile",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(
        list(result), _pct_expected(args[0], args[1], args[2] if len(args) > 2 else False)
    ),
    cases=(
        (_TARGET, _PEERS),
        (_TARGET, _PEERS, True),
        (_TARGET, []),
        (_T2, _P2),
        (_ALLNAN, [pd.Series([1.0, 2.0])]),
    ),
)


def test_the_rank_label_contract_holds():
    assert _LABEL_CONTRACT.check(_rank_label) == len(_LABELS) + 1


def test_the_rank_label_values():
    for k, v in _LABELS.items():
        assert _rank_label(k) == v, k
    assert _rank_label(float("nan")) == "Unknown"


def test_the_label_boundaries_are_strict():
    assert _rank_label(19.99) == "Laggard"
    assert _rank_label(20.0) == "Below Average"
    assert _rank_label(79.99) == "Above Average"
    assert _rank_label(80.0) == "Leader"


def test_the_percentile_contract_holds():
    assert _PCT_CONTRACT.check(_compute_daily_percentile) == 5


def test_the_percentile_values():
    assert _close(list(_compute_daily_percentile(_TARGET, _PEERS)), _PCT_EXPECTED["normal"])
    assert _close(list(_compute_daily_percentile(_TARGET, _PEERS, True)), _PCT_EXPECTED["invert"])
    assert _close(list(_compute_daily_percentile(_T2, _P2)), _PCT_EXPECTED["single"])


def test_the_no_peer_and_all_nan_cases():
    assert _compute_daily_percentile(_TARGET, []).isna().all()
    assert _compute_daily_percentile(_ALLNAN, [pd.Series([1.0, 2.0])]).isna().all()


def test_the_contract_refuses_the_inclusive_label_mutation():
    def inclusive_label(rank: float) -> str:
        """Bad: uses <= so 20.0 becomes 'Laggard'."""
        if np.isnan(rank):
            return "Unknown"
        for threshold, label in (
            (20.0, "Laggard"),
            (40.0, "Below Average"),
            (60.0, "Average"),
            (80.0, "Above Average"),
            (100.1, "Leader"),
        ):
            if rank <= threshold:
                return label
        return "Leader"

    assert inclusive_label(20.0) != _rank_label(20.0)
    try:
        _LABEL_CONTRACT.check(inclusive_label)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the inclusive label boundary.
        pass
    else:
        raise AssertionError("the clause accepted an inclusive label boundary")


def test_the_contract_refuses_the_wrong_direction_mutation():
    def wrong_direction(target_series, peer_series_list, invert=False):
        """Bad: ignores `invert` (always higher-is-better)."""
        if not peer_series_list:
            return pd.Series(np.nan, index=target_series.index)
        matrix = pd.concat([target_series, *peer_series_list], axis=1)
        result = pd.Series(np.nan, index=target_series.index)
        for idx in target_series.index:
            row = matrix.loc[idx].dropna()
            if len(row) < 2:
                continue
            target_val = row.iloc[0]
            if np.isnan(target_val):
                continue
            all_vals = row.values
            result[idx] = float(np.sum(all_vals <= target_val)) / len(all_vals) * 100
        return result

    assert not _close(list(wrong_direction(_TARGET, _PEERS, True)), _PCT_EXPECTED["invert"])
    try:
        _PCT_CONTRACT.check(wrong_direction)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the ignored invert flag.
        pass
    else:
        raise AssertionError("the clause accepted an ignored invert flag")
