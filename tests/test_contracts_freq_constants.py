"""R235: fourth contract -- the frequency constants.

Two functions here are loaded: `get_vol_annualization` is the number every
volatility in the report is scaled by, and `get_hurst_vol_annualization` is
the corrected version of it (R215 found a *daily* stdev labelled "annualised",
a 15.87x understatement, so the scaling factor is the exact thing that goes
wrong silently).

The rule is stated against the PUBLISHED table, not against the function's
body: whatever `PERIODS_PER_YEAR` says for a frequency is what the annualisation
factor must be derived from, and an unknown frequency must fall back to the
daily default rather than to 1 or to an exception.
"""

from __future__ import annotations

import math

from operator1.contracts import Contract, ContractViolation, checked
from operator1.freq_constants import (
    PERIODS_PER_YEAR,
    get_hurst_vol_annualization,
    get_periods_per_year,
    get_rolling_quarter,
    get_vol_annualization,
)

_KNOWN = tuple(PERIODS_PER_YEAR)
_UNKNOWN = ("not_a_frequency", "", "ZZ")


def _ensures_periods(args, kwargs, result) -> bool:
    freq = args[0] if args else None
    if freq is None:
        # Current thread-local; the answer must still be one the table publishes.
        return result in PERIODS_PER_YEAR.values()
    if freq in PERIODS_PER_YEAR:
        return result == PERIODS_PER_YEAR[freq]
    # An unknown frequency falls back to the daily default, never to 1 or an error.
    return result == PERIODS_PER_YEAR["D"]


PERIODS_CONTRACT = Contract(
    name="get_periods_per_year",
    requires=None,
    ensures=_ensures_periods,
    cases=tuple((f,) for f in (*_KNOWN, *_UNKNOWN)),
)


def _ensures_vol_annualization(args, kwargs, result) -> bool:
    freq = args[0] if args else None
    ppy = get_periods_per_year(freq)
    # The factor must be exactly sqrt(T) for that frequency's period count.
    return math.isclose(result, math.sqrt(ppy), rel_tol=1e-12)


VOL_CONTRACT = Contract(
    name="get_vol_annualization",
    requires=None,
    ensures=_ensures_vol_annualization,
    cases=tuple((f,) for f in (*_KNOWN, *_UNKNOWN)),
)


def _ensures_hurst(args, kwargs, result) -> bool:
    hurst = args[0] if args else kwargs.get("hurst", 0.5)
    freq = args[1] if len(args) > 1 else kwargs.get("freq")
    ppy = get_periods_per_year(freq)
    h = max(0.1, min(0.9, hurst))  # the documented clamp
    return math.isclose(result, ppy**h, rel_tol=1e-12)


HURST_CONTRACT = Contract(
    name="get_hurst_vol_annualization",
    requires=None,
    ensures=_ensures_hurst,
    cases=tuple((h, f) for h in (0.1, 0.4, 0.5, 0.6, 0.9, 0.0, 1.0, 5.0, -1.0) for f in _KNOWN),
)


def test_the_period_table_contract_holds():
    assert PERIODS_CONTRACT.check(get_periods_per_year) == len(PERIODS_CONTRACT.cases)


def test_the_vol_annualisation_contract_holds():
    assert VOL_CONTRACT.check(get_vol_annualization) == len(VOL_CONTRACT.cases)


def test_the_hurst_contract_holds():
    assert HURST_CONTRACT.check(get_hurst_vol_annualization) == len(HURST_CONTRACT.cases)


def test_annualisation_is_the_square_root_of_the_published_period_count():
    """The relation the report's every volatility depends on."""
    for freq, ppy in PERIODS_PER_YEAR.items():
        assert get_vol_annualization(freq) == math.sqrt(ppy), freq
    assert math.isclose(get_vol_annualization("D"), 15.874507866387544, rel_tol=1e-12)


def test_hurst_at_one_half_reduces_to_sqrt_t():
    """H=0.5 is the i.i.d. case, so the corrected factor must equal the plain one."""
    for freq in _KNOWN:
        plain = get_vol_annualization(freq)
        corrected = get_hurst_vol_annualization(0.5, freq)
        assert math.isclose(corrected, plain, rel_tol=1e-12), freq


def test_hurst_is_clamped_to_the_documented_range():
    """A Hurst outside [0, 1] must not blow the factor up or shrink it to nothing."""
    for freq in ("D", "Q"):
        base = get_hurst_vol_annualization(0.1, freq)
        assert get_hurst_vol_annualization(0.0, freq) == base
        assert get_hurst_vol_annualization(-1.0, freq) == base
        top = get_hurst_vol_annualization(0.9, freq)
        assert get_hurst_vol_annualization(1.0, freq) == top
        assert get_hurst_vol_annualization(5.0, freq) == top


def test_the_contract_refuses_two_broken_bodies():
    """Both broken bodies take the REAL signature.

    Measured first attempt: the annualisation body took `ppy` instead of `freq`, so
    calling it with ("D",) raised ValueError and the contract "refused" it through the
    exception path -- while the weakened `ensures` (return True) passed all nine tests.
    A broken body must fail ON ITS ANSWER, or the falsification proves nothing.
    """

    def annualises_with_the_period_count(freq: str | None = None) -> float:
        """The R215 bug shape: no square root, so vol is understated by ~15.9x at D."""
        return float(get_periods_per_year(freq))

    def forgets_the_quarter_table(freq: str | None = None) -> int:
        """Falls back to the daily constant instead of the published table."""
        return 252

    for broken, contract in (
        (annualises_with_the_period_count, VOL_CONTRACT),
        (forgets_the_quarter_table, PERIODS_CONTRACT),
    ):
        try:
            contract.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(
            f"the clause accepted a broken body: {broken.__name__} -- its answer is wrong "
            "but satisfies `ensures`, so the clause has no discriminating power"
        )


def test_the_rolling_quarter_table_is_consistent_with_the_period_counts():
    """63 at D, 1 at Q -- a quarter is a quarter at every frequency."""
    for freq, ppy in PERIODS_PER_YEAR.items():
        rq = get_rolling_quarter(freq)
        assert rq == max(1, round(ppy / 4)), (freq, rq, ppy)


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_vol_annualization, VOL_CONTRACT)
    assert math.isclose(wrapped("Q"), 2.0, rel_tol=1e-12)
    assert getattr(wrapped, "__wrapped__", None) is get_vol_annualization
