"""R367: hundred-and-thirty-second contract -- `monitoring.evaluation_charts`' four pure
ordering/coercion helpers the charts depend on.

The four docstrings state their rules:

    _finite: "Return *value* as a finite float, or ``None``. The report deliberately
    stores ``nan`` for 'not enough data' rather than 0. Every chart must treat ``nan`` as
    absent, or it would draw a confident zero bar for a metric that was never measured."

    _ordered_horizons: "Horizon labels from *mapping*, in trading-day order, unknown ones
    last."

    _sorted_dict: "Size-stratum labels sorted by their numeric lower bound (not
    lexically). ``size_stratified_coverage`` keys look like ``"0-19 (too small...)"``.
    Sorted as strings, ``"100+"`` would come before ``"20-99"``."

    _bucket_sort_key: "Sort ``q1..qN`` numerically, so ``q10`` follows ``q2`` rather than
    ``q1``."

Measured and pinned:

* `_finite`: **None for None, NaN, Inf and a non-numeric string**; 1.5 -> 1.5 and `"2"` ->
  2.0;
* `_ordered_horizons` uses `_HORIZON_ORDER = ['1d','5d','21d','63d','252d']` and appends
  the unknown labels **alphabetically** (`['1d','252d','aa','zz']`);
* `_sorted_dict` orders the size strata by their **numeric lower bound**
  (`0-19`, `20-99`, `100+` -- not the lexical `0-19`, `100+`, `20-99`);
* `_bucket_sort_key` is **numeric for `q1..qN`** and pushes a non-numeric label to the end
  (`q1, q2, q10, q23` -- not `q1, q10, q2, q23`).

**The discriminating case is the numeric ordering.** A body using plain
`sorted(mapping)` still returns a list of the right length and would draw the
size-stratified chart with **`100+` before `20-99`**, and the quantile chart with `q10`
before `q2` --- the exact reversal both docstrings warn about. The clause pins both.

NOT pinned here: the chart builders themselves (they return Plotly figures) and the
coverage/width metrics they read.
"""

from __future__ import annotations

import math

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring.evaluation_charts import (
    _HORIZON_ORDER,
    _bucket_sort_key,
    _finite,
    _ordered_horizons,
    _sorted_dict,
)


def _ensures_finite(args, _kwargs, result) -> bool:
    value = args[0]
    try:
        f = float(value)
    except (TypeError, ValueError):
        return result is None
    # THE RULE: a non-finite value is absent, never 0
    return (result is None) if not math.isfinite(f) else abs(result - f) < 1e-12


def _ensures_ordered(args, _kwargs, result) -> bool:
    mapping = args[0]
    if not isinstance(result, list):
        return False
    # THE RULE: the known horizons in trading-day order, then the unknown alphabetically
    expected = [h for h in _HORIZON_ORDER if h in mapping]
    expected += sorted(k for k in mapping if k not in _HORIZON_ORDER)
    return result == expected


def _ensures_sorted_dict(args, _kwargs, result) -> bool:
    mapping = args[0]
    if not isinstance(result, list):
        return False

    # THE RULE: order by the NUMERIC lower bound of the label, not lexically
    def key(item: tuple[str, object]) -> tuple[int, str]:
        label = str(item[0])
        head = label.split("-")[0].split("+")[0].strip()
        try:
            return (int(head), label)
        except ValueError:
            return (10**9, label)

    return result == sorted(mapping.items(), key=key)


def _ensures_bucket_key(args, _kwargs, result) -> bool:
    name = args[0]
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    digits = "".join(ch for ch in str(name) if ch.isdigit())
    # THE RULE: q1..qN sort numerically; a label with no digits goes last
    return result == (int(digits) if digits else 10**6, str(name))


_FINITE_CASES = ((None,), (float("nan"),), (float("inf"),), ("abc",), (1.5,), ("2",))
_ORDERED_CASES = (({"252d": 1, "zz": 2, "1d": 3, "aa": 4},), ({},))
_SORTED_DICT_CASES = (
    ({"100+": 1, "20-99": 2, "0-19 (too small)": 3},),
    ({},),
    ({"zzz": 1},),
)
_BUCKET_CASES = (("q1",), ("q2",), ("q10",), ("q23",), ("zz",), ("",))

FINITE_CONTRACT = Contract(
    name="_finite", requires=None, ensures=_ensures_finite, cases=_FINITE_CASES
)
ORDERED_CONTRACT = Contract(
    name="_ordered_horizons", requires=None, ensures=_ensures_ordered, cases=_ORDERED_CASES
)
SORTED_DICT_CONTRACT = Contract(
    name="_sorted_dict", requires=None, ensures=_ensures_sorted_dict, cases=_SORTED_DICT_CASES
)
BUCKET_CONTRACT = Contract(
    name="_bucket_sort_key", requires=None, ensures=_ensures_bucket_key, cases=_BUCKET_CASES
)


def test_the_four_contracts_hold():
    assert FINITE_CONTRACT.check(_finite) == len(_FINITE_CASES)
    assert ORDERED_CONTRACT.check(_ordered_horizons) == len(_ORDERED_CASES)
    assert SORTED_DICT_CONTRACT.check(_sorted_dict) == len(_SORTED_DICT_CASES)
    assert BUCKET_CONTRACT.check(_bucket_sort_key) == len(_BUCKET_CASES)


def test_finite_treats_nan_inf_and_non_numeric_as_absent():
    assert _finite(None) is None
    assert _finite(float("nan")) is None
    assert _finite(float("inf")) is None
    assert _finite("abc") is None
    assert _finite(1.5) == 1.5
    assert _finite("2") == 2.0


def test_the_horizons_are_trading_day_order_then_alphabetical():
    assert _HORIZON_ORDER == ["1d", "5d", "21d", "63d", "252d"]
    got = _ordered_horizons({"252d": 1, "zz": 2, "1d": 3, "aa": 4})
    assert got == ["1d", "252d", "aa", "zz"], got
    assert _ordered_horizons({}) == []


def test_the_size_strata_sort_by_their_numeric_lower_bound():
    """The discriminating rule: `100+` must come AFTER `20-99`, not before it."""
    got = [k for k, _ in _sorted_dict({"100+": 1, "20-99": 2, "0-19 (too small)": 3})]
    assert got == ["0-19 (too small)", "20-99", "100+"], got
    assert sorted(["100+", "20-99", "0-19"])[0] == "0-19"
    lexical = sorted({"100+": 1, "20-99": 2, "0-19 (too small)": 3})
    assert lexical != got, "the numeric order accidentally matches the lexical one"


def test_the_quantile_buckets_sort_numerically():
    assert _bucket_sort_key("q10")[0] == 10
    assert _bucket_sort_key("zz")[0] == 10**6
    got = sorted(["q1", "q10", "q2", "q23"], key=_bucket_sort_key)
    assert got == ["q1", "q2", "q10", "q23"], got


def test_the_contract_refuses_a_body_that_sorts_the_strata_lexically():
    def lexical_strata(mapping: dict) -> list[tuple[str, object]]:
        """The pre-contract shortcut: plain `sorted(mapping.items())`."""
        return sorted(mapping.items())

    frame = {"100+": 1, "20-99": 2, "0-19 (too small)": 3}
    keys = [k for k, _ in lexical_strata(frame)]
    assert keys[0] == "0-19 (too small)"
    assert keys[1] == "100+"
    try:
        SORTED_DICT_CONTRACT.check(lexical_strata)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the lexical sort.
        pass
    else:
        raise AssertionError("the clause accepted a lexical sort of the size strata")
    assert not _ensures_sorted_dict((frame,), {}, lexical_strata(frame)), (
        "the clause accepted `100+` before `20-99`"
    )
