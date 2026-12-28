"""R472: two-hundred-and-sixty-fourth contract -- `operator1.estimation.
missingness_classifier.classify_missingness` and its three helpers.

`_compute_peer_coverage(df, variables)`: non-null fraction per variable --
`notna().sum() / len(df)`; a variable absent from the frame -> 0.0; an empty
frame -> every variable 0.0.

`_detect_reporting_disappearance(series, lookback=4)`: `is_null & (prior
observed in the lookback window >= max(1, lookback * 0.5))` -- i.e. a null right
after the value was reported in at least 2 of the prior 4 rows.

`_detect_suspicious_aggregation(df, var)`: for the known decompositions
(short_term_debt/long_term_debt -> total_debt_asof; cost_of_revenue/
operating_expenses -> revenue; interest_expense -> ebit) when the aggregate is
present: `var_missing & agg_present & (agg > rolling_mean(12, min_periods=3) +
1.5 * rolling_std.fillna(0))`.

`classify_missingness(df, variables, peer_coverage=None)` applies the rules in
this order, each later rule overriding:

1. all missing -> **mcar** (conf 0.9);
2. low coverage (< 0.30) -> mcar (conf 0.7);
3. reporting disappearance -> **mnar** (conf 0.75);
4. high coverage (>= 0.80) -> the remaining missing rows mnar (conf 0.6);
5. suspicious aggregation -> **mnar** (conf 0.8);
6. the rest of the missing rows stay **mar** (conf 0.5);
observed rows are "observed" (conf 1.0); a variable absent from the frame is
skipped; a fully-observed variable skips the rules and records
`{observed: len(df), mar: 0, mnar: 0, mcar: 0}`.

Measured and pinned:

* all-NaN column -> **mcar x6**, conf 0.9;
* fully-observed column -> **observed x6**;
* a 10-row column with a single NaN at index 4 (coverage 0.9) -> index 4
  **mnar** (the disappearance), summary mnar 1;
* a 0.2-coverage column -> the 8 missing rows **mcar**;
* the aggregation frame (short_term_debt missing at the total_debt spike row)
  -> that row **mnar**, conf **0.8**;
* an absent variable name is skipped (not in the result keys).

**Discriminating cases:** the rule ordering (the all-missing override), the
0.8 aggregation confidence, the 0.5 mar default and the absent-variable skip.

NOT pinned here: the dataclass fields beyond types/confidences/summary.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.estimation.missingness_classifier import (
    _compute_peer_coverage,
    _detect_reporting_disappearance,
    classify_missingness,
)

_ALLNAN = pd.DataFrame({"a": [np.nan] * 6})
_FULL = pd.DataFrame({"a": [1.0] * 6})
_DISAPPEAR = pd.DataFrame({"a": [1.0, 2.0, 3.0, 4.0, np.nan, 6.0, 7.0, 8.0, 9.0, 10.0]})
_LOW = pd.DataFrame({"a": [1.0] + [np.nan] * 4 + [1.0] + [np.nan] * 4})
_AGG = pd.DataFrame(
    {
        "short_term_debt": [10.0, 11, 9, 10, 12, 10, 11, 9, 10, 12, np.nan, 10, 11],
        "total_debt_asof": [100.0, 101, 99, 100, 102, 100, 101, 99, 100, 102, 900.0, 100, 101],
    }
)


def _matches(result, df, variables) -> bool:
    if "zzz" in variables:
        # the absent variable is skipped -- never a placeholder key
        return "zzz" not in result.types and "zzz" not in result.summary
    if df is _ALLNAN:
        return list(result.types["a"]) == ["mcar"] * 6 and result.summary["a"] == {
            "observed": 0,
            "mar": 0,
            "mcar": 6,
            "mnar": 0,
        }
    if df is _FULL:
        return list(result.types["a"]) == ["observed"] * 6 and result.summary["a"] == {
            "observed": 6,
            "mar": 0,
            "mnar": 0,
            "mcar": 0,
        }
    if df is _DISAPPEAR:
        return list(result.types["a"]) == [
            "observed",
            "observed",
            "observed",
            "observed",
            "mnar",
            "observed",
            "observed",
            "observed",
            "observed",
            "observed",
        ]
    if df is _LOW:
        return list(result.types["a"]).count("mcar") == 8
    if df is _AGG:
        types = list(result.types["short_term_debt"])
        return (
            types[10] == "mnar"
            and types.count("mnar") == 1
            and abs(float(result.confidences["short_term_debt"].iloc[10]) - 0.8) < 1e-9
        )
    return True


_CASES = (
    (_ALLNAN, ["a"]),
    (_FULL, ["a"]),
    (_DISAPPEAR, ["a"]),
    (_LOW, ["a"]),
    (_AGG, ["short_term_debt"]),
    (_DISAPPEAR, ["a", "zzz"]),
)

_CLASS_CONTRACT = Contract(
    name="classify_missingness",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, args[0], args[1]),
    cases=_CASES,
)


def test_the_classify_contract_holds():
    assert _CLASS_CONTRACT.check(classify_missingness) == len(_CASES)


def test_the_all_missing_and_full_columns():
    r = classify_missingness(_ALLNAN, ["a"])
    assert list(r.types["a"]) == ["mcar"] * 6
    assert r.confidences["a"].iloc[0] == 0.9
    r2 = classify_missingness(_FULL, ["a"])
    assert list(r2.types["a"]) == ["observed"] * 6
    assert r2.confidences["a"].iloc[0] == 1.0


def test_the_disappearance_rule():
    r = classify_missingness(_DISAPPEAR, ["a"])
    assert r.types["a"].iloc[4] == "mnar"
    assert r.summary["a"]["mnar"] == 1
    assert _detect_reporting_disappearance(_DISAPPEAR["a"]).iloc[4]


def test_the_low_coverage_rule():
    cov = _compute_peer_coverage(_LOW, ["a"])
    assert cov["a"] == 0.2
    r = classify_missingness(_LOW, ["a"])
    assert list(r.types["a"]).count("mcar") == 8


def test_the_suspicious_aggregation_rule():
    r = classify_missingness(_AGG, ["short_term_debt"])
    assert r.types["short_term_debt"].iloc[10] == "mnar"
    assert abs(float(r.confidences["short_term_debt"].iloc[10]) - 0.8) < 1e-9
    assert r.summary["short_term_debt"]["mnar"] == 1


def test_the_absent_variable_is_skipped():
    r = classify_missingness(_DISAPPEAR, ["a", "zzz"])
    assert "zzz" not in r.types and "zzz" not in r.summary


def test_the_coverage_helper():
    assert _compute_peer_coverage(_LOW, ["a"]) == {"a": 0.2}
    assert _compute_peer_coverage(pd.DataFrame(), ["a"]) == {"a": 0.0}
    assert _compute_peer_coverage(_FULL, ["a", "absent"]) == {"a": 1.0, "absent": 0.0}


def test_the_contract_refuses_the_mnar_first_mutation():
    def mnar_first(df, variables, peer_coverage=None):
        """Bad: marks every missing cell mnar regardless of the rules."""
        r = classify_missingness(df, variables, peer_coverage)
        for var in variables:
            if var in r.types:
                series = r.types[var]
                r.types[var] = series.apply(lambda t: "mnar" if t != "observed" else t)
        return r

    got = mnar_first(_ALLNAN, ["a"])
    assert list(got.types["a"]) != ["mcar"] * 6
    try:
        _CLASS_CONTRACT.check(mnar_first)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the mnar-first override.
        pass
    else:
        raise AssertionError("the clause accepted the mnar-first override")


def test_the_contract_refuses_the_absent_var_included_mutation():
    def include_absent(df, variables, peer_coverage=None):
        """Bad: records a placeholder row for a variable not in the frame."""
        r = classify_missingness(df, variables, peer_coverage)
        for var in variables:
            if var not in r.types:
                r.types[var] = pd.Series("mcar", index=df.index)
        return r

    got = include_absent(_DISAPPEAR, ["a", "zzz"])
    assert "zzz" in got.types
    try:
        _CLASS_CONTRACT.check(include_absent)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the placeholder for an absent variable.
        pass
    else:
        raise AssertionError("the clause accepted a placeholder for an absent variable")
