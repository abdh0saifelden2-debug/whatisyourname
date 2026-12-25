"""R359: hundred-and-twenty-fourth contract -- `earnings_smoothing`'s Benford chi-squared
and the Beneish-M8 extractor that used to read a field that never existed.

The two functions state their rules:

    _benford_chi_squared: "Compute chi-squared deviation from Benford's Law first-digit
    distribution. Returns a chi-squared statistic. Higher = more deviation from expected.
    None if insufficient data (<30 values)."

    _extract_beneish_m8: "Return the Beneish M8 score from a ``FinancialHealthResult`` (or
    dict). ``FinancialHealthResult`` exposes ``beneish_m: BeneishMResult`` ... whose score
    is ``beneish_m.m_score`` ... Earlier code read flat attributes (``beneish_m_score``,
    ``fh_beneish_m_score``) that never existed, so this value was always ``None`` and both
    the Component-1 score and the M5/M8 agreement check silently degraded."

Measured and pinned:

* **the chi-squared is small for a Benford-conforming sample** (1000 digits drawn from
  the Benford law -> **5.205**) and **large for a non-conforming one** (all ones ->
  **232.193**) -- the "higher = more deviation" direction;
* **fewer than 30 positive values -> `None`** (10 values, and an all-negative array since
  negatives are filtered out first);
* **zeros are filtered** (100 ones plus 50 zeros gives the same 232.193 as 100 ones);
* **the first digit is taken from the integer form** (`f"{v:.0f}"`: 123 -> 1, 456 -> 4,
  789 -> 7 -> **145.897**);
* **`_extract_beneish_m8` reads the documented nested path** (`beneish_m.m_score` ->
  **-1.75**), a **dict key `beneish_m_score`** -> -2.5, a **flat attribute** ->
  -3.0 (tolerated), and **`None` for None or a missing field**.

**The discriminating case is the nested path.** A body reading only the flat
`beneish_m_score` (the pre-fix behaviour the docstring records) still returns a float or
None and would be **always None for a real `FinancialHealthResult`** -- both the
Component-1 score and the M5/M8 agreement check silently degrade. The clause pins the
nested read.

NOT pinned here: `compute_earnings_smoothing` itself (it needs raw quarterly filings) and
the other smoothing components.
"""

from __future__ import annotations

import types
from collections import Counter

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.earnings_smoothing import (
    _benford_chi_squared,
    _extract_beneish_m8,
)

_DIGITS = np.random.default_rng(0).choice(
    range(1, 10), size=1000, p=[np.log10(1 + 1 / d) for d in range(1, 10)]
)


def _ensures_chi(args, _kwargs, result) -> bool:
    values = args[0]
    if not isinstance(result, float):
        return result is None
    positive = values[values > 0]
    if len(positive) < 30:
        return result is None
    first_digits = []
    for v in positive:
        s = f"{v:.0f}"
        if s and s[0].isdigit() and s[0] != "0":
            first_digits.append(int(s[0]))
    if len(first_digits) < 30:
        return result is None
    # THE RULE: the Benford chi-squared over the nine digits
    observed = Counter(first_digits)
    n = len(first_digits)
    expected_chi = 0.0
    for digit in range(1, 10):
        expected = np.log10(1 + 1 / digit) * n
        if expected > 0:
            expected_chi += (observed.get(digit, 0) - expected) ** 2 / expected
    return abs(result - expected_chi) < 1e-9


def _ensures_beneish(args, _kwargs, result) -> bool:
    fh_result = args[0]
    # THE RULE: the dict key, then the NESTED `beneish_m.m_score`, then the flat name
    if fh_result is None:
        return result is None
    if isinstance(fh_result, dict):
        return result == fh_result.get("beneish_m_score")
    nested = getattr(fh_result, "beneish_m", None)
    if nested is not None:
        value = getattr(nested, "m_score", None)
        if value is not None:
            return result == value
    return result == getattr(fh_result, "beneish_m_score", None)


_CHI_CASES = (
    (_DIGITS.astype(float),),
    (np.ones(100),),
    (np.array([1.0] * 10),),
    (np.array([-1.0] * 100),),
    (np.r_[np.ones(100), np.zeros(50)],),
    (np.array([123.0, 456.0, 789.0] * 20),),
)
_BENEISH_CASES = (
    ({"beneish_m_score": -2.5, "beneish_m": None},),
    ({"x": 1},),
    (types.SimpleNamespace(beneish_m=types.SimpleNamespace(m_score=-1.75)),),
    (types.SimpleNamespace(beneish_m_score=-3.0),),
    (types.SimpleNamespace(x=1),),
    (None,),
)

CHI_CONTRACT = Contract(
    name="_benford_chi_squared", requires=None, ensures=_ensures_chi, cases=_CHI_CASES
)
BENEISH_CONTRACT = Contract(
    name="_extract_beneish_m8", requires=None, ensures=_ensures_beneish, cases=_BENEISH_CASES
)


def test_the_two_contracts_hold():
    assert CHI_CONTRACT.check(_benford_chi_squared) == len(_CHI_CASES)
    assert BENEISH_CONTRACT.check(_extract_beneish_m8) == len(_BENEISH_CASES)


def test_a_benford_conforming_sample_scores_small_and_a_non_conforming_one_large():
    conforming = _benford_chi_squared(_DIGITS.astype(float))
    assert conforming is not None and conforming < 30, conforming
    non_conforming = _benford_chi_squared(np.ones(100))
    assert non_conforming is not None and non_conforming > 100, non_conforming
    assert non_conforming > conforming


def test_the_chi_squared_needs_thirty_positive_values():
    assert _benford_chi_squared(np.array([1.0] * 10)) is None
    assert _benford_chi_squared(np.array([-1.0] * 100)) is None, "negatives were not filtered"
    # zeros are filtered too, so 100 ones + 50 zeros == 100 ones
    assert _benford_chi_squared(np.r_[np.ones(100), np.zeros(50)]) == _benford_chi_squared(
        np.ones(100)
    )


def test_the_first_digit_comes_from_the_integer_form():
    got = _benford_chi_squared(np.array([123.0, 456.0, 789.0] * 20))
    assert got is not None and abs(got - 145.897) < 0.01, got


def test_the_beneish_extractor_reads_the_nested_path_and_the_tolerated_fallbacks():
    """The discriminating rule: `beneish_m.m_score`, not the flat name alone."""
    nested = types.SimpleNamespace(beneish_m=types.SimpleNamespace(m_score=-1.75))
    assert _extract_beneish_m8(nested) == -1.75
    assert _extract_beneish_m8({"beneish_m_score": -2.5}) == -2.5
    assert _extract_beneish_m8(types.SimpleNamespace(beneish_m_score=-3.0)) == -3.0
    assert _extract_beneish_m8(None) is None
    assert _extract_beneish_m8(types.SimpleNamespace(x=1)) is None


def test_the_contract_refuses_a_body_that_reads_only_the_flat_attribute():
    def flat_only(fh_result: object | None) -> float | None:
        """The pre-fix body: the flat `beneish_m_score` that never existed on a real result."""
        if fh_result is None:
            return None
        if isinstance(fh_result, dict):
            return fh_result.get("beneish_m_score")
        return getattr(fh_result, "beneish_m_score", None)

    nested = types.SimpleNamespace(
        beneish_m=types.SimpleNamespace(m_score=-1.75),
        fh_beneish_m_score=-1.75,
    )
    assert flat_only(nested) is None, "the flat-only body unexpectedly read a value"
    try:
        BENEISH_CONTRACT.check(flat_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the flat-only body.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the nested path")
    assert not _ensures_beneish((nested,), {}, flat_only(nested)), (
        "the clause accepted None for a real FinancialHealthResult"
    )
