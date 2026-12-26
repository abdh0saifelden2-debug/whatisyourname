"""R356: hundred-and-twenty-first contract -- `prediction_ledger`'s interval metrics and
the horizon ordering.

The docstrings state the rules:

    mae: "Mean absolute error.  ``nan`` when no usable pairs exist." (and the
    `zip(..., strict=True)` comment: "a length mismatch between predictions and actuals is
    a caller bug. Silently truncating to the shorter side would report an MAE over a
    subset while looking like a full comparison.")

    empirical_coverage: "Fraction of realised values inside ``[lower, upper]``. Bands with
    a non-finite bound are excluded, and the usable count is returned alongside so a
    caller never reports coverage from an empty set."

    winkler_interval_score: "width + non-coverage penalty ... Penalises a miss by
    ``2/alpha`` times the distance outside the band, so narrowing an interval to look
    sharp is immediately punished when it fails to cover."

    _ordered_horizons: "Horizon items in trading-day order; unknown labels last,
    alphabetical."

    coverage_vs_nominal_gap: "Returns ``nan`` when coverage was never measured -- 0 would
    read as 'perfectly calibrated', which is the opposite of the truth."

Measured and pinned:

* **mae**: `[1,2,3]` vs `[2,2,2]` is **0.6667**; a `None` pair is skipped (`[1,None]` vs
  `[2,2]` -> **1.0**); an empty input is **nan**; and a **length mismatch raises**
  (`zip(strict=True)`);
* **empirical_coverage**: 1 of 2 inside -> **(0.5, 2)**; a record with a non-finite
  bound is excluded and an empty set is **(nan, 0)**;
* **mean_interval_width**: `[0,2]` and `[1,4]` -> **(2.5, 2)**;
* **winkler_interval_score**: a covered point -> **(2.0, 1)** (the width); a **miss** at
  5 against `[0, 2]` -> **(62.0, 1)** = `2 + (2/0.1)*3`; and `alpha=2.0` (out of range)
  -> **(nan, 0)**;
* **_ordered_horizons**: the known `1d, 5d, 21d, 63d, 252d` first in that order, then
  the unknown labels **alphabetically** (`["1d","252d","aa","zz"]`);
* **coverage_vs_nominal_gap**: `0.85` vs `0.90` -> **0.05**; `nan` -> **nan**; `0.9` vs
  `0.9` -> 0.0.

**The discriminating case is the `nan`-for-unmeasured rule.** A body returning **0.0**
for a missing coverage still returns a float and would read as "perfectly calibrated" --
the docstring says that is "the opposite of the truth". The clause pins the nan.

NOT pinned here: `summarise`, `render_report_markdown`, `information_coefficient_stability`
and the disk I/O (`read_ledger`, `append_predictions`, `rewrite_ledger`).
"""

from __future__ import annotations

import math

import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring.prediction_ledger import (
    _ordered_horizons,
    coverage_vs_nominal_gap,
    empirical_coverage,
    mae,
    mean_interval_width,
    winkler_interval_score,
)

_KNOWN = ["1d", "5d", "21d", "63d", "252d"]


def _finite(value) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def _ensures_mae(args, _kwargs, result) -> bool:
    pred, actual = args[0], args[1]
    if not isinstance(result, float):
        return False
    pairs = [
        abs(pf - af)
        for p, a in zip(pred, actual, strict=True)
        if (pf := _finite(p)) is not None and (af := _finite(a)) is not None
    ]
    if not pairs:
        return math.isnan(result)
    return abs(result - sum(pairs) / len(pairs)) < 1e-12


def _ensures_coverage(args, _kwargs, result) -> bool:
    scored = args[0]
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    frac, n = result
    usable = inside = 0
    for rec in scored or []:
        realised = _finite(rec.get("realised"))
        lo = _finite(rec.get("lower"))
        hi = _finite(rec.get("upper"))
        if realised is None or lo is None or hi is None:
            continue
        usable += 1
        if lo <= realised <= hi:
            inside += 1
    # THE RULE: an empty usable set is (nan, 0), never a 0.0 coverage
    if usable == 0:
        return math.isnan(frac) and n == 0
    return n == usable and abs(frac - inside / usable) < 1e-12


def _ensures_winkler(args, kwargs, result) -> bool:
    scored = args[0]
    alpha = args[1] if len(args) > 1 else kwargs.get("alpha", 0.10)
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    score, n = result
    if not 0.0 < alpha < 1.0:
        return math.isnan(score) and n == 0
    total = 0.0
    usable = 0
    for rec in scored or []:
        realised = _finite(rec.get("realised"))
        lo = _finite(rec.get("lower"))
        hi = _finite(rec.get("upper"))
        if realised is None or lo is None or hi is None or hi < lo:
            continue
        penalty = 0.0
        if realised < lo:
            penalty = (2.0 / alpha) * (lo - realised)
        elif realised > hi:
            penalty = (2.0 / alpha) * (realised - hi)
        total += (hi - lo) + penalty
        usable += 1
    if usable == 0:
        return math.isnan(score) and n == 0
    return n == usable and abs(score - total / usable) < 1e-12


def _ensures_ordered(args, _kwargs, result) -> bool:
    mapping = args[0]
    if not isinstance(result, list):
        return False
    expected = [(h, mapping[h]) for h in _KNOWN if h in mapping] + sorted(
        (k, v) for k, v in mapping.items() if k not in _KNOWN
    )
    return result == expected


def _ensures_gap(args, kwargs, result) -> bool:
    lo = _finite(args[0])
    hi = _finite(args[1] if len(args) > 1 else kwargs.get("nominal", 0.90))
    if lo is None or hi is None:
        # THE RULE: unmeasured coverage is nan, NEVER 0.0 ("perfectly calibrated")
        return isinstance(result, float) and math.isnan(result)
    return isinstance(result, float) and abs(result - abs(lo - hi)) < 1e-12


_COVERAGE_RECORDS = [
    {"realised": 1.0, "lower": 0.0, "upper": 2.0},
    {"realised": 5.0, "lower": 0.0, "upper": 2.0},
]

CAR_CONTRACT = Contract(
    name="mae",
    requires=None,
    ensures=_ensures_mae,
    cases=(([1, 2, 3], [2, 2, 2]), ([1, None], [2, 2]), ([], [])),
)
COVERAGE_CONTRACT = Contract(
    name="empirical_coverage",
    requires=None,
    ensures=_ensures_coverage,
    cases=((_COVERAGE_RECORDS,), ([{"realised": None, "lower": 0, "upper": 2}],), ([],)),
)
WINKLER_CONTRACT = Contract(
    name="winkler_interval_score",
    requires=None,
    ensures=_ensures_winkler,
    cases=(
        ([{"realised": 1.0, "lower": 0.0, "upper": 2.0}],),
        ([{"realised": 5.0, "lower": 0.0, "upper": 2.0}],),
        ([{"realised": 1.0, "lower": 0.0, "upper": 2.0}], 2.0),
    ),
)
ORDERED_CONTRACT = Contract(
    name="_ordered_horizons",
    requires=None,
    ensures=_ensures_ordered,
    cases=(({"252d": 1, "zz": 2, "1d": 3, "aa": 4},), ({},)),
)
GAP_CONTRACT = Contract(
    name="coverage_vs_nominal_gap",
    requires=None,
    ensures=_ensures_gap,
    cases=((0.85,), (float("nan"),), (0.9, 0.9)),
)


def test_the_five_contracts_hold():
    assert CAR_CONTRACT.check(mae) == 3
    assert COVERAGE_CONTRACT.check(empirical_coverage) == 3
    assert WINKLER_CONTRACT.check(winkler_interval_score) == 3
    assert ORDERED_CONTRACT.check(_ordered_horizons) == 2
    assert GAP_CONTRACT.check(coverage_vs_nominal_gap) == 3


def test_mae_skips_unknowns_and_rejects_a_length_mismatch():
    assert abs(mae([1, 2, 3], [2, 2, 2]) - 2.0 / 3.0) < 1e-12
    assert mae([1, None], [2, 2]) == 1.0
    assert math.isnan(mae([], []))
    with pytest.raises(ValueError):
        mae([1, 2], [1])


def test_coverage_and_width_return_the_usable_count():
    assert empirical_coverage(_COVERAGE_RECORDS) == (0.5, 2)
    frac, n = empirical_coverage([{"realised": None, "lower": 0, "upper": 2}])
    assert math.isnan(frac) and n == 0
    empty_frac, empty_n = empirical_coverage([])
    assert math.isnan(empty_frac) and empty_n == 0
    assert mean_interval_width([{"lower": 0, "upper": 2}, {"lower": 1, "upper": 4}]) == (2.5, 2)


def test_the_winkler_score_is_width_plus_the_two_over_alpha_penalty():
    covered = winkler_interval_score([{"realised": 1.0, "lower": 0.0, "upper": 2.0}])
    assert abs(covered[0] - 2.0) < 1e-12 and covered[1] == 1
    miss = winkler_interval_score([{"realised": 5.0, "lower": 0.0, "upper": 2.0}])
    assert abs(miss[0] - 62.0) < 1e-12, miss
    bad_alpha = winkler_interval_score([{"realised": 1.0, "lower": 0.0, "upper": 2.0}], 2.0)
    assert math.isnan(bad_alpha[0]) and bad_alpha[1] == 0


def test_the_horizons_are_ordered_by_trading_days_then_unknown_alphabetically():
    got = [h for h, _ in _ordered_horizons({"252d": 1, "zz": 2, "1d": 3, "aa": 4})]
    assert got == ["1d", "252d", "aa", "zz"], got
    assert _ordered_horizons({}) == []


def test_the_coverage_gap_is_nan_when_coverage_was_never_measured():
    """The discriminating rule: nan, not 0.0 ("perfectly calibrated")."""
    assert abs(coverage_vs_nominal_gap(0.85) - 0.05) < 1e-12
    assert math.isnan(coverage_vs_nominal_gap(float("nan")))
    assert coverage_vs_nominal_gap(0.9, 0.9) == 0.0


def test_the_contract_refuses_a_body_that_returns_zero_for_unmeasured_coverage():
    def zero_gap(coverage: float, nominal: float = 0.90) -> float:
        """The pre-contract shortcut: a missing coverage reads as 0.0 = calibrated."""
        lo = _finite(coverage)
        if lo is None:
            return 0.0
        return abs(lo - float(nominal))

    try:
        GAP_CONTRACT.check(zero_gap)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 0.0-for-nan body.
        pass
    else:
        raise AssertionError("the clause accepted 0.0 for an unmeasured coverage")
    assert not _ensures_gap((float("nan"),), {}, zero_gap(float("nan"))), (
        "the clause accepted 0.0 where the docstring says nan"
    )
