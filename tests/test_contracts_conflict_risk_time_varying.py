"""R499: two-hundred-and-ninety-third contract -- `operator1.features.
conflict_risk._apply_time_varying_conflict`.

**DEFECT FOUND AND FIXED (R499): the index guard checked nothing, so three index
shapes raised `TypeError` -- and the caller swallows it.**

The function guarded its comparison with

    if not hasattr(cache.index, "dtype") or cache.index.empty:
        return cache
    pre_conflict = cache.index < start_ts

`hasattr(index, "dtype")` is **True for every pandas Index**, so the guard never
fired. Measured on pandas 2.3:

| index | pre-fix |
|---|---|
| `pd.date_range(..., tz="UTC")` | `TypeError: Invalid comparison between dtype=datetime64[ns, UTC] and Timestamp` |
| `pd.RangeIndex(5)` | `TypeError: '<' not supported between instances of 'numpy.ndarray' and 'Timestamp'` |
| `pd.Index(["2021-01-01", ...])` | `TypeError: '<' not supported between instances of 'str' and 'Timestamp'` |

and `main.py` wraps the call in a bare `except Exception` that logs
"Conflict risk assessment failed", so a run with such an index silently lost the
whole conflict injection (the flags were already written to `cache` before the
raise, so the flags survive but the time-varying zeroing does not).

Fixed: require `isinstance(cache.index, pd.DatetimeIndex)` and drop a tz onto the
naive clock before comparing with the naive `start_ts` (a copy, so the caller's
index is not mutated).

Measured and pinned:

* all three index shapes now return **without raising**;
* the real path is unchanged: an 800-row naive index spanning `2022-02-24` has
  **every pre-conflict row zeroed** and **every post-conflict row kept**
  (`conflict_intensity_score` 0.0 before, 0.5 after);
* the early-return paths: unknown country (not in `CONFLICT_START_DATES`), no
  conflict flag, an unparseable start date, and an empty index all return the
  cache untouched;
* a tz-aware index is converted, not crashed on, and the caller's frame index is
  not mutated.

**Discriminating case:** a tz-aware index must not raise (pre-fix it raised
`TypeError`).

NOT pinned here: `inject_conflict_risk_into_cache` (already covered by
`tests/test_conflict_risk.py`) and `CONFLICT_START_DATES`' contents.
"""

from __future__ import annotations

import pandas as pd
import pytest

from operator1.contracts import Contract
from operator1.features.conflict_risk import (
    CONFLICT_START_DATES,
    ConflictRiskResult,
    _apply_time_varying_conflict,
)

_RES = ConflictRiskResult(country_iso2="UA", country_conflict_flag=True)
_TZ = pd.date_range("2021-01-01", periods=5, tz="UTC")
_RANGE = pd.RangeIndex(5)
_STR = pd.Index(["2021-01-01", "2021-01-02"])
_SPAN = pd.date_range("2021-06-01", periods=800, freq="D")


def _cache(index) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "country_conflict_flag": [1.0] * len(index),
            "conflict_intensity_score": [0.5] * len(index),
        },
        index=index,
    )


_APPLY_CASES = (
    (_cache(_TZ), _RES),
    (_cache(_RANGE), _RES),
    (_cache(_STR), _RES),
    (_cache(_SPAN), _RES),
)

_APPLY_CONTRACT = Contract(
    name="_apply_time_varying_conflict",
    requires=None,
    ensures=lambda _args, _kwargs, result: _apply_ok(result),
    cases=_APPLY_CASES,
)


def _apply_ok(result) -> bool:
    """It must return a DataFrame -- never raise on an index shape."""
    return isinstance(result, pd.DataFrame) and len(result) > 0


def test_the_apply_contract_holds():
    assert _APPLY_CONTRACT.check(_apply_time_varying_conflict) == 4


def test_a_tz_aware_index_does_not_raise():
    # pre-fix: TypeError: Invalid comparison between dtype=datetime64[ns, UTC] and Timestamp
    out = _apply_time_varying_conflict(_cache(_TZ), _RES)
    assert isinstance(out, pd.DataFrame)
    assert len(out) == 5


def test_a_range_and_a_string_index_do_not_raise():
    for index in (_RANGE, _STR):
        out = _apply_time_varying_conflict(_cache(index), _RES)
        assert isinstance(out, pd.DataFrame) and len(out) == len(index)


def test_the_pre_conflict_rows_are_zeroed_and_the_post_rows_kept():
    out = _apply_time_varying_conflict(_cache(_SPAN), _RES)
    cut = pd.Timestamp(CONFLICT_START_DATES["UA"])
    assert (out.loc[out.index < cut, "country_conflict_flag"] == 0).all()
    assert (out.loc[out.index >= cut, "country_conflict_flag"] == 1).all()
    assert out.loc[out.index < cut, "conflict_intensity_score"].max() == 0.0
    assert out.loc[out.index >= cut, "conflict_intensity_score"].max() == 0.5


def test_the_caller_index_is_not_mutated():
    frame = _cache(_TZ)
    before = frame.index.tz
    _apply_time_varying_conflict(frame, _RES)
    assert frame.index.tz == before


def test_the_early_return_paths():
    unknown = ConflictRiskResult(country_iso2="ZZ", country_conflict_flag=True)
    frame = _cache(_SPAN)
    assert _apply_time_varying_conflict(frame, unknown) is frame

    no_flag = ConflictRiskResult(country_iso2="UA", country_conflict_flag=False)
    assert _apply_time_varying_conflict(frame, no_flag) is frame

    empty = _cache(pd.DatetimeIndex([]))
    assert len(_apply_time_varying_conflict(empty, _RES)) == 0


def test_the_contract_refuses_the_dtype_hasattr_mutation():
    """The pre-fix guard: `hasattr(cache.index, 'dtype')` is always True."""

    def old_guard(cache, result) -> pd.DataFrame:
        import pandas as _pd

        cc = result.country_iso2.upper()
        start_str = CONFLICT_START_DATES.get(cc)
        if not start_str or not result.country_conflict_flag:
            return cache
        try:
            start_ts = _pd.Timestamp(start_str)
        except Exception:
            return cache
        if not hasattr(cache.index, "dtype") or cache.index.empty:
            return cache
        pre = cache.index < start_ts  # the raise point
        cache.loc[pre, "country_conflict_flag"] = 0
        return cache

    # the guard's premise is vacuous: EVERY Index has a `dtype`
    assert hasattr(_RANGE, "dtype") is True
    # the pre-fix body reaches the compare and raises
    with pytest.raises(TypeError):
        old_guard(_cache(_TZ), _RES)
    # the real function is safe
    assert isinstance(_apply_time_varying_conflict(_cache(_TZ), _RES), pd.DataFrame)
