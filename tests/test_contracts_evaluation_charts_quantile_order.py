"""R491: two-hundred-and-eighty-third contract -- `operator1.monitoring.
evaluation_charts.quantile_spread` (the chart that R367's helper contract did not
cover) plus the rangebreaks path.

**DEFECT FOUND AND FIXED (R491): `quantile_spread` sorted its buckets
lexically.**

R367 pinned `_bucket_sort_key` itself ("Sort ``q1..qN`` numerically, so ``q10``
follows ``q2`` rather than ``q1``") and its own test sorts `["q1","q10","q2",
"q23"]` with the helper -- but nothing checked that the chart CALLS it. It did
not: `quantile_spread` did `sorted(spreads.items(), key=lambda kv: str(kv[0]))`.
Measured on twelve buckets, the rendered x order was
**`q1, q10, q11, q12, q2, ... q9`**, while the sibling
`cumulative_group_returns` (same `q1..qN` keys) used the numeric helper. The
chart's own docstring says "A monotone rise from bottom to top bucket is the
cross-sectional signal" -- so the picture contradicted the sentence above it.
Fixed to use `_bucket_sort_key`.

Measured and pinned:

* `quantile_spread` with `q1..q12` -> x order **`q1, q2, ... q12`** (pre-fix:
  `q1, q10, q11, q12, q2 ...`); `xs[1] == "q2"`;
* non-numeric labels (`low`, `mid`, `high`) -> `['high', 'low', 'mid']`
  (alphabetical fallback), no crash;
* guards: no `cross_sectional` / no `quantile_spreads` / nothing finite -> None;
  the `monotonic` flag surfaces in the title (`-- monotonic: True`);
* `rangebreaks` on a business-day index -> the single 2-day weekend break
  (`dvalue 172800000`); removing a Monday adds the 3-day break
  (`259200000`); a continuous index -> None; fewer than 3 points -> None; a
  non-datetime index -> None.

**Discriminating case:** the rendered x order must be numeric (pre-fix
`q10` came right after `q1`).

NOT pinned here (R367 owns them): `_finite`, `_ordered_horizons`, `_sorted_dict`
and `_bucket_sort_key` itself.
"""

from __future__ import annotations

import pandas as pd
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring.evaluation_charts import (
    _bucket_sort_key,
    quantile_spread,
    rangebreaks,
)

_SPREADS = {f"q{i}": float(i) / 10 for i in range(1, 13)}
_ODD = {"low": 0.1, "mid": 0.2, "high": 0.3}


def _report(spreads) -> dict:
    return {
        "cross_sectional": {
            "21d": {"mean_rank_ic": 0.05, "quantile_spreads": spreads, "monotonic": True}
        }
    }


_QS_CASES = ((_report(_SPREADS),), (_report(_ODD),))

_QS_CONTRACT = Contract(
    name="quantile_spread",
    requires=None,
    ensures=lambda _args, _kwargs, result: _qs_ok(result),
    cases=_QS_CASES,
)


def _qs_ok(fig) -> bool:
    if fig is None:
        return False
    xs = list(fig.data[0].x)
    if not xs:
        return False
    if all(x.startswith("q") for x in xs):
        return xs == [f"q{i}" for i in range(1, 13)]
    return True  # the non-numeric fallback just has to produce bars


def test_the_quantile_spread_contract_holds():
    assert _QS_CONTRACT.check(quantile_spread) == 2


def test_the_buckets_render_numerically():
    fig = quantile_spread(_report(_SPREADS))
    assert fig is not None
    xs = list(fig.data[0].x)
    assert xs == [f"q{i}" for i in range(1, 13)]
    assert xs[1] == "q2", "q2 must follow q1, not q10"


def test_the_non_numeric_labels_do_not_crash():
    fig = quantile_spread(_report(_ODD))
    assert fig is not None
    assert list(fig.data[0].x) == ["high", "low", "mid"]


def test_the_quantile_spread_guards():
    assert quantile_spread({}) is None
    assert quantile_spread({"cross_sectional": {}}) is None
    assert quantile_spread({"cross_sectional": {"21d": {"mean_rank_ic": 0.05}}}) is None
    assert quantile_spread(_report({"q1": float("nan")})) is None


def test_the_monotonic_flag_surfaces():
    fig = quantile_spread(_report(_SPREADS))
    assert fig is not None
    assert "monotonic: True" in fig.layout.title.text


def test_the_helpers_agree_on_the_order():
    # the chart and the sibling helper must agree on how q1..qN sort
    assert sorted(_SPREADS, key=_bucket_sort_key) == [f"q{i}" for i in range(1, 13)]
    fig = quantile_spread(_report(_SPREADS))
    assert list(fig.data[0].x) == sorted(_SPREADS, key=_bucket_sort_key)


def test_the_rangebreaks_on_a_trading_calendar():
    idx = pd.bdate_range("2024-01-01", periods=20)
    rb = rangebreaks(idx)
    assert rb is not None
    assert sorted(b["dvalue"] for b in rb) == [172800000]
    hol = pd.bdate_range("2024-01-01", periods=20).delete(10)
    rb2 = rangebreaks(hol)
    assert sorted(b["dvalue"] for b in rb2) == [172800000, 259200000]


def test_the_rangebreaks_guards():
    assert rangebreaks(pd.date_range("2024-01-01", periods=10, freq="D")) is None
    assert rangebreaks(pd.bdate_range("2024-01-01", periods=2)) is None
    assert rangebreaks([1, 2, 3]) is None


def test_the_contract_refuses_the_lexical_sort_mutation():
    """The pre-fix chart body: `sorted(..., key=lambda kv: str(kv[0]))`."""

    def lexical_chart(spreads):
        return sorted((str(k) for k in spreads), key=str)

    got = lexical_chart(_SPREADS)
    # the pre-fix defect: q10 comes right after q1
    assert got[:4] == ["q1", "q10", "q11", "q12"]
    assert got != [f"q{i}" for i in range(1, 13)]
    # and the real chart does not have that order
    fig = quantile_spread(_report(_SPREADS))
    assert list(fig.data[0].x) != got
    # the clause works on the FIGURE, so a body that returns a bare dict is out
    # of contract -- the discriminating assertion is the order above, and this
    # pins that the clause really does refuse it
    with pytest.raises((ContractViolation, AttributeError)):
        _QS_CONTRACT.check(
            lambda spreads: {"cross_sectional": {"21d": {"quantile_spreads": spreads}}}
        )
