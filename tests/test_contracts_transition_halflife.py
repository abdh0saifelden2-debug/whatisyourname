"""R422: two-hundred-and-fourteenth contract -- `analysis.adaptive_model_params.
compute_transition_halflife`, the regime transition blend half-life from switch-point
durations.

The docstring states the formula, the parameter and the range:

    Compute regime transition blend half-life from switch point durations.
    half_life = median(transition_durations) / 2
    Returns int >= 2. Typically 3-15 days.

The body walks the switch points, reads `days_in_mode` at each switch date from the
timeline when the column exists, then:
**`max(2, int(median/2))` and `min(..., 30)`**; every missing-input path returns the
`default` (5).

Measured and pinned:

* **the formula** \u2014 switch points at days 10, 20, 40 with `days_in_mode` equal to the
  row index give median 20 -> **halflife 10**;
* **`None`, a `base` of `None`, one switch point, a timeline without `days_in_mode`, and
  switch dates not in the index all return `default`** \u2014 measured 5 each, and
  `default=7` when passed;
* **the `max(2, ...)` floor** \u2014 a median duration of 4 gives `int(4/2) = 2`, and a
  median under 4 would still be 2 (measured on a median-4 frame -> **2**);
* **the 30-day cap** \u2014 a frame whose two switch dates carry 100 and 200 gives **30**
  (measured; uncapped it would be 75);
* **two switch points on the SAME date give the floor**: measured durations [1, 1] ->
  median 1 -> **2** (not the default);
* a `days_in_mode` of 0 is skipped, which is why the shared-date frame above takes the
  durations it does.

**The discriminating case is the 30-day cap.** A body without `min(halflife, 30)` returns
**75** for the two-duration frame where the real body returns 30 \u2014 a blend half-life of
75 days would smear a regime switch across months. The clause pins the 30.

**The second discriminating case is the `max(2, ...)` floor.** A body returning
`int(median/2)` unfloored returns **1** for a median of 3 (and 0 for 1), where the real
body floors at 2; the docstring's "int >= 2" is exactly this floor.

NOT pinned here: `compute_garman_klass_factor` (R421), `compute_pid_gains` (R420),
`compute_blend_weights` (R419), the Hurst pair (417) and the rest of the module.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_model_params import compute_transition_halflife
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.bdate_range("2024-01-01", periods=60)
_TIMELINE = pd.DataFrame({"days_in_mode": list(range(1, 61))}, index=_INDEX)
_NORMAL = SimpleNamespace(
    base=SimpleNamespace(
        switch_points=[{"date": _INDEX[9]}, {"date": _INDEX[19]}, {"date": _INDEX[39]}],
        timeline=_TIMELINE,
    )
)
_ONE_SP = SimpleNamespace(
    base=SimpleNamespace(switch_points=[{"date": _INDEX[9]}], timeline=_TIMELINE)
)
_NO_COLUMN = SimpleNamespace(
    base=SimpleNamespace(
        switch_points=[{"date": _INDEX[9]}, {"date": _INDEX[19]}],
        timeline=pd.DataFrame({"x": [1]}, index=_INDEX),
    )
)
_BIG = SimpleNamespace(
    base=SimpleNamespace(
        switch_points=[{"date": _INDEX[0]}, {"date": _INDEX[2]}],
        timeline=pd.DataFrame(
            {"days_in_mode": [100, 1, 200, 300, 1, 1, 1, 1, 1, 1]},
            index=pd.bdate_range("2024-01-01", periods=10),
        ),
    )
)
_MEDIAN4 = SimpleNamespace(
    base=SimpleNamespace(
        switch_points=[{"date": _INDEX[0]}, {"date": _INDEX[1]}],
        timeline=pd.DataFrame(
            {"days_in_mode": [5, 3, 9, 1, 1, 1, 1, 1, 1, 1]},
            index=pd.bdate_range("2024-01-01", periods=10),
        ),
    )
)
_ZEROS = SimpleNamespace(
    base=SimpleNamespace(
        switch_points=[{"date": _INDEX[0]}, {"date": _INDEX[0]}],
        timeline=_TIMELINE,
    )
)
_MISSING_DATES = SimpleNamespace(
    base=SimpleNamespace(
        switch_points=[{"date": "not in index"}, {"date": "also not"}],
        timeline=_TIMELINE,
    )
)


def _expected(result_obj, default: int = 5) -> int:
    """The rule the docstring states, in the body's own order."""
    if result_obj is None:
        return default
    base = getattr(result_obj, "base", None)
    if base is None:
        return default
    switch_points = getattr(base, "switch_points", [])
    if len(switch_points) < 2:
        return default
    durations: list[int] = []
    timeline = getattr(base, "timeline", None)
    if timeline is not None and "days_in_mode" in timeline.columns:
        for sp in switch_points:
            date = sp.get("date")
            if date and date in timeline.index:
                days = int(timeline.loc[date, "days_in_mode"])
                if days > 0:
                    durations.append(days)
    if not durations:
        return default
    halflife = max(2, int(float(np.median(durations)) / 2))
    return min(halflife, 30)


_CASES = (
    (_NORMAL,),
    (None,),
    (None, 7),
    (SimpleNamespace(base=None),),
    (_ONE_SP,),
    (_NO_COLUMN,),
    (_BIG,),
    (_MEDIAN4,),
    (_ZEROS,),
    (_MISSING_DATES,),
)

HALFLIFE_CONTRACT = Contract(
    name="compute_transition_halflife",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == _expected(args[0], args[1] if len(args) > 1 else 5)
    ),
    cases=_CASES,
)


def test_the_halflife_contract_holds():
    assert HALFLIFE_CONTRACT.check(compute_transition_halflife) == len(_CASES)


def test_the_formula_median_over_two():
    assert compute_transition_halflife(_NORMAL) == 10


def test_every_missing_input_returns_the_default():
    for obj in (None, SimpleNamespace(base=None), _ONE_SP, _NO_COLUMN, _MISSING_DATES):
        assert compute_transition_halflife(obj) == 5, obj
    # measured: two switch points on the SAME date give durations [1, 1] -> median 1 ->
    # the max(2, ...) floor, i.e. 2 (not the default)
    assert compute_transition_halflife(_ZEROS) == 2
    assert compute_transition_halflife(None, 7) == 7


def test_the_floor_is_two_and_the_cap_is_thirty():
    assert compute_transition_halflife(_MEDIAN4) == 2
    assert compute_transition_halflife(_BIG) == 30


def test_the_contract_refuses_a_body_without_the_cap():
    def no_cap(result_obj, default: int = 5) -> int:
        """The broken shape: no 30-day cap, so a long duration smears the blend."""
        if result_obj is None:
            return default
        base = getattr(result_obj, "base", None)
        if base is None:
            return default
        switch_points = getattr(base, "switch_points", [])
        if len(switch_points) < 2:
            return default
        durations: list[int] = []
        timeline = getattr(base, "timeline", None)
        if timeline is not None and "days_in_mode" in timeline.columns:
            for sp in switch_points:
                date = sp.get("date")
                if date and date in timeline.index:
                    days = int(timeline.loc[date, "days_in_mode"])
                    if days > 0:
                        durations.append(days)
        if not durations:
            return default
        return max(2, int(float(np.median(durations)) / 2))

    # measured: median([100, 200]) = 150, / 2 = 75 uncapped (the real body caps at 30)
    assert no_cap(_BIG) == 75, "the real body caps at 30"
    try:
        HALFLIFE_CONTRACT.check(no_cap)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the uncapped body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the 30-day cap")


def test_the_contract_refuses_a_body_without_the_floor():
    def no_floor(result_obj, default: int = 5) -> int:
        """The broken shape: int(median/2) with no max(2, ...) floor."""
        if result_obj is None:
            return default
        base = getattr(result_obj, "base", None)
        if base is None:
            return default
        switch_points = getattr(base, "switch_points", [])
        if len(switch_points) < 2:
            return default
        durations: list[int] = []
        timeline = getattr(base, "timeline", None)
        if timeline is not None and "days_in_mode" in timeline.columns:
            for sp in switch_points:
                date = sp.get("date")
                if date and date in timeline.index:
                    days = int(timeline.loc[date, "days_in_mode"])
                    if days > 0:
                        durations.append(days)
        if not durations:
            return default
        return min(int(float(np.median(durations)) / 2), 30)

    assert no_floor(_MEDIAN4) == 2, "median 4 / 2 is 2 either way"
    # a median of 3 floors to 2 in the real body, 1 in the unfloored one
    median3 = SimpleNamespace(
        base=SimpleNamespace(
            switch_points=[{"date": _INDEX[0]}, {"date": _INDEX[1]}],
            timeline=pd.DataFrame(
                {"days_in_mode": [3, 3, 3, 1, 1, 1, 1, 1, 1, 1]},
                index=pd.bdate_range("2024-01-01", periods=10),
            ),
        )
    )
    assert no_floor(median3) == 1, "the real body floors it at 2"
    assert compute_transition_halflife(median3) == 2
    try:
        HALFLIFE_CONTRACT.check(no_floor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unfloored body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the max(2,) floor")
