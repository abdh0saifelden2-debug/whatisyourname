"""R388: hundred-and-fifty-third and hundred-and-fifty-fourth contracts --
`cache_handler.detect_frequency_from_dates` (the filing-cadence classifier that
decides whether a statement is resampled quarterly, semiannually or annually) and
`cache_handler.classify_variable` (the stock/flow split that decides *how* a
column is interpolated).

**Part A -- `detect_frequency_from_dates`.** The docstring names the four
outcomes ("quarterly", "semiannual", "annual", "unknown"). The body states the
measure at its site -- `median_gap = float(np.median(gaps))` -- and the three
thresholds:

    median_gap < 120  -> "quarterly"
    median_gap < 250  -> "semiannual"
    median_gap < 500  -> "annual"
    otherwise         -> "unknown"

plus the guard `len(filing_dates) < 2 -> "unknown"`.

Measured and pinned: fewer than two dates is `unknown`; the buckets break at
exactly **119/120**, **249/250** and **499/500** days; the dates are sorted
before differencing, so an out-of-order list still classifies (a 366-day pair
given as `[T+366, T]` gives `annual`, not a negative gap); and the statistic is
the **median, not the mean** -- gaps `(90, 90, 900)` are a quarterly filer with
one long hole, and the mean (360) would call it `annual`.

**The discriminating case is the median.** A body using `np.mean(gaps)` returns
a valid member of the same four-value range and would resample a quarterly
filer as an annual one, quietly replacing 270 days of real filings with a
carried-forward flat line. The clause pins the median.

**RECORDED DIVERGENCE (no edit):** the docstring promises one of four strings;
the body satisfies that on every input, including the empty list, so there is
nothing to fix here.

NOT pinned: `FREQUENCY_CONFIG`, `detect_native_filing_frequency` and the
per-market cadence tables.

**Part B -- `classify_variable`.** The docstring states three outcomes;
`STOCK_VARIABLES` and `FLOW_VARIABLES` are two members of a *stock* (level) and
a *flow* (period) partition, and the body checks stock first. Measured and
pinned: the two frozensets are **disjoint** (the docstring implies one answer per
name -- an overlap would make the answer depend on the order of two `if`s
instead of on the data), a stock name gives `stock`, a flow name gives `flow`,
and anything else, including the empty string, gives `unknown`.

**The discriminating case is the membership tests.** A body that returned a
constant loses the stock/flow distinction entirely, and a body that swept both
sets into one would label `total_assets` a flow -- interpolating a balance as a
period quantity. The clause pins the partition and the third answer.

NOT pinned: `interpolate_statement_to_frequency`, `apply_edge_policy` and the
resamplers.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.steps.cache_handler import (
    FLOW_VARIABLES,
    STOCK_VARIABLES,
    classify_variable,
    detect_frequency_from_dates,
)

_T0 = pd.Timestamp("2020-01-01")


def _days(*offsets: int) -> list[pd.Timestamp]:
    return [_T0 + pd.Timedelta(days=d) for d in offsets]


_FREQ_BUCKETS = ("quarterly", "semiannual", "annual", "unknown")


def _ensures_detect_frequency(args, _kwargs, result) -> bool:
    (filing_dates,) = args
    # THE RULE: the answer is always one of the four documented strings
    if result not in _FREQ_BUCKETS:
        return False
    # THE RULE: fewer than two filings cannot establish a cadence
    if len(filing_dates) < 2:
        return result == "unknown"
    dates = sorted(filing_dates)
    gaps = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
    # THE RULE: the statistic is the MEDIAN gap, not the mean
    median_gap = float(np.median(gaps))
    if median_gap < 120:
        expected = "quarterly"
    elif median_gap < 250:
        expected = "semiannual"
    elif median_gap < 500:
        expected = "annual"
    else:
        expected = "unknown"
    return result == expected


_FREQ_CASES = (
    ([],),
    (_days(0),),
    (_days(0, 90),),
    (_days(0, 119),),
    (_days(0, 120),),
    (_days(0, 249),),
    (_days(0, 250),),
    (_days(0, 499),),
    (_days(0, 500),),
    (_days(366, 0),),
    (_days(0, 91, 182, 273, 366),),
    (_days(0, 90, 180, 1080),),
)

DETECT_FREQUENCY_CONTRACT = Contract(
    name="detect_frequency_from_dates",
    requires=None,
    ensures=_ensures_detect_frequency,
    cases=_FREQ_CASES,
)


def _ensures_classify_variable(args, _kwargs, result) -> bool:
    (col_name,) = args
    # THE RULE: the stock and flow sets are disjoint, so one name has one answer
    if STOCK_VARIABLES & FLOW_VARIABLES:
        return False
    if result not in ("stock", "flow", "unknown"):
        return False
    # THE RULE: a member of STOCK_VARIABLES is a stock, a member of FLOW_VARIABLES a flow
    if col_name in STOCK_VARIABLES:
        return result == "stock"
    if col_name in FLOW_VARIABLES:
        return result == "flow"
    # THE RULE: anything else, including the empty string, is unknown
    return result == "unknown"


VAR_CASES = (
    ("total_assets",),
    ("revenue",),
    ("not_a_column",),
    ("",),
)

CLASSIFY_VARIABLE_CONTRACT = Contract(
    name="classify_variable", requires=None, ensures=_ensures_classify_variable, cases=VAR_CASES
)


def test_the_frequency_contract_holds():
    assert DETECT_FREQUENCY_CONTRACT.check(detect_frequency_from_dates) == len(_FREQ_CASES)


def test_fewer_than_two_filings_is_unknown():
    assert detect_frequency_from_dates([]) == "unknown"
    assert detect_frequency_from_dates(_days(0)) == "unknown"


def test_the_buckets_break_at_exactly_120_250_and_500_days():
    assert detect_frequency_from_dates(_days(0, 119)) == "quarterly"
    assert detect_frequency_from_dates(_days(0, 120)) == "semiannual"
    assert detect_frequency_from_dates(_days(0, 249)) == "semiannual"
    assert detect_frequency_from_dates(_days(0, 250)) == "annual"
    assert detect_frequency_from_dates(_days(0, 499)) == "annual"
    assert detect_frequency_from_dates(_days(0, 500)) == "unknown"


def test_out_of_order_dates_still_classify():
    """The body sorts before differencing, so a reversed pair is not a negative gap."""
    assert detect_frequency_from_dates(_days(366, 0)) == "annual"


def test_the_statistic_is_the_median_not_the_mean():
    """The discriminating rule: gaps 90/90/900 are quarterly, but the mean (360) is annual."""
    dates = _days(0, 90, 180, 1080)
    assert detect_frequency_from_dates(dates) == "quarterly"
    gaps = [90, 90, 900]
    assert sum(gaps) / len(gaps) == 360.0, "the mean gap really is in the annual bucket"


def test_the_contract_refuses_a_mean_gap_body():
    def mean_gap_body(filing_dates: list[pd.Timestamp]) -> str:
        """The pre-contract shortcut: the mean instead of the median."""
        if len(filing_dates) < 2:
            return "unknown"
        dates = sorted(filing_dates)
        gaps = [(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)]
        mean_gap = sum(gaps) / len(gaps)
        if mean_gap < 120:
            return "quarterly"
        if mean_gap < 250:
            return "semiannual"
        if mean_gap < 500:
            return "annual"
        return "unknown"

    dates = _days(0, 90, 180, 1080)
    assert mean_gap_body(dates) == "annual", "the falsification must actually give the wrong answer"
    try:
        DETECT_FREQUENCY_CONTRACT.check(mean_gap_body)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the mean-gap body.
        pass
    else:
        raise AssertionError("the clause accepted a body using the mean gap")


def test_the_variable_contract_holds():
    assert CLASSIFY_VARIABLE_CONTRACT.check(classify_variable) == len(VAR_CASES)


def test_the_stock_and_flow_sets_are_disjoint():
    assert not (STOCK_VARIABLES & FLOW_VARIABLES), sorted(STOCK_VARIABLES & FLOW_VARIABLES)


def test_a_stock_name_is_a_stock_and_a_flow_name_is_a_flow():
    assert classify_variable("total_assets") == "stock"
    assert classify_variable("revenue") == "flow"
    assert classify_variable("not_a_column") == "unknown"
    assert classify_variable("") == "unknown"


def test_the_variable_contract_refuses_a_body_with_no_membership_tests():
    def flat_body(col_name: str) -> str:
        """The broken shape: the partition collapses into one answer."""
        return "flow"

    assert flat_body("total_assets") == "flow", "a balance sheet line mislabelled a flow"
    for broken in (flat_body,):
        try:
            CLASSIFY_VARIABLE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the clause must refuse the partition-blind body.
            pass
        else:
            raise AssertionError("the clause accepted a constant answer")
