"""R465: two-hundred-and-fifty-seventh contract -- `operator1.freq_constants.
is_quarter_end`, `get_annualize_mult`, `get_rolling_month`, `get_rolling_year`.

(The R235 contract in `test_contracts_freq_constants.py` pins
`get_vol_annualization` / `get_hurst_vol_annualization`; this file pins the
remaining four helpers.)

The four helpers, all table-driven from the module's single-source constants:

* `is_quarter_end(month, day) -> bool`: True exactly for the four financial
  period ends in `QUARTER_END_DAYS` -- (3,31), (6,30), (9,30), (12,31). The
  Rust port is primary when installed (`rust_extension().is_quarter_end(month,
  day, QUARTER_END_DAYS)`); the Python body is `(month, day) in
  QUARTER_END_DAYS.values()`.
* `get_annualize_mult(freq=None) -> float`: `ANNUALIZE_MULT.get(freq or
  get_freq(), 1.0)` -- D 1.0, W 1.0, M 1.0, Q **4.0**, S 2.0, A 1.0; unknown ->
  1.0.
* `get_rolling_month(freq=None) -> int`: `PERIODS_PER_MONTH.get(freq or
  get_freq(), 21)` -- D **21**, W 4, M/Q/S/A 1; unknown -> 21.
* `get_rolling_year(freq=None)`: an alias for `get_periods_per_year` -- D 252,
  W 52, M 12, Q 4, S 2, A 1; unknown -> 252.

Measured and pinned:

* `is_quarter_end` True for the four period ends and False for (1,31), (3,30),
  (6,31), (12,30), (2,28);
* the annualize/month/year values for D/W/M/Q/S/A;
* an unknown freq and `None` (with the thread-local default 'D') fall back to
  the daily defaults.

**Discriminating cases:** the exact four-accept set (the wrong-day pair 3/30 and
6/31 must be False), the Q-quarter annualize 4.0 and S 2.0, the month table's
21 for daily, and the unknown-freq fallbacks.

NOT pinned here: `get_freq`, `get_periods_per_year`, `get_vol_annualization`.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.freq_constants import (
    get_annualize_mult,
    get_rolling_month,
    get_rolling_year,
    is_quarter_end,
)

_QE_TRUE = ((3, 31), (6, 30), (9, 30), (12, 31))
_QE_FALSE = ((1, 31), (3, 30), (6, 31), (12, 30), (2, 28), (0, 0))
_FREQS = ("D", "W", "M", "Q", "S", "A", "X", None)

_ANNUALIZE = {"D": 1.0, "W": 1.0, "M": 1.0, "Q": 4.0, "S": 2.0, "A": 1.0}
_MONTH = {"D": 21, "W": 4, "M": 1, "Q": 1, "S": 1, "A": 1}
_YEAR = {"D": 252, "W": 52, "M": 12, "Q": 4, "S": 2, "A": 1}

_QE_CONTRACT = Contract(
    name="is_quarter_end",
    requires=None,
    ensures=lambda args, _kwargs, result: result == (args in _QE_TRUE),
    cases=_QE_TRUE + _QE_FALSE,
)
_ANN_CONTRACT = Contract(
    name="get_annualize_mult",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _ANNUALIZE.get(args[0], 1.0),
    cases=tuple((f,) for f in _FREQS),
)
_MONTH_CONTRACT = Contract(
    name="get_rolling_month",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _MONTH.get(args[0], 21),
    cases=tuple((f,) for f in _FREQS),
)
_YEAR_CONTRACT = Contract(
    name="get_rolling_year",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _YEAR.get(args[0], 252),
    cases=tuple((f,) for f in _FREQS),
)


def test_the_quarter_end_contract_holds():
    assert _QE_CONTRACT.check(is_quarter_end) == len(_QE_TRUE) + len(_QE_FALSE)


def test_the_quarter_end_accepts_and_rejects():
    for md in _QE_TRUE:
        assert is_quarter_end(*md) is True, md
    for md in _QE_FALSE:
        assert is_quarter_end(*md) is False, md


def test_the_annualize_contract_holds():
    assert _ANN_CONTRACT.check(get_annualize_mult) == len(_FREQS)


def test_the_annualize_values():
    for f in _FREQS:
        assert get_annualize_mult(f) == _ANNUALIZE.get(f, 1.0), f


def test_the_month_contract_holds():
    assert _MONTH_CONTRACT.check(get_rolling_month) == len(_FREQS)


def test_the_month_values():
    for f in _FREQS:
        assert get_rolling_month(f) == _MONTH.get(f, 21), f


def test_the_year_contract_holds():
    assert _YEAR_CONTRACT.check(get_rolling_year) == len(_FREQS)


def test_the_year_values():
    for f in _FREQS:
        assert get_rolling_year(f) == _YEAR.get(f, 252), f


def test_the_contract_refuses_the_wrong_quarter_end_mutation():
    def wrong_quarter_end(month: int, day: int) -> bool:
        """Bad: treats (3, 30) as a period end."""
        return (month, day) in ((3, 31), (6, 30), (9, 30), (12, 31), (3, 30))

    assert wrong_quarter_end(3, 30) is not is_quarter_end(3, 30)
    try:
        _QE_CONTRACT.check(wrong_quarter_end)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong period-end set.
        pass
    else:
        raise AssertionError("the clause accepted a wrong period-end set")


def test_the_contract_refuses_the_wrong_annualize_mutation():
    def wrong_annualize(freq=None) -> float:
        """Bad: the quarterly annualize multiplier is 1.0 instead of 4.0."""
        table = {"D": 1.0, "W": 1.0, "M": 1.0, "Q": 1.0, "S": 2.0, "A": 1.0}
        return table.get(freq or "D", 1.0)

    assert wrong_annualize("Q") != get_annualize_mult("Q")
    try:
        _ANN_CONTRACT.check(wrong_annualize)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong annualize multiplier.
        pass
    else:
        raise AssertionError("the clause accepted a wrong annualize multiplier")


def test_the_contract_refuses_the_wrong_month_default_mutation():
    def wrong_month(freq=None) -> int:
        """Bad: unknown frequency falls back to 63 (the quarter count) not 21."""
        table = {"D": 21, "W": 4, "M": 1, "Q": 1, "S": 1, "A": 1}
        return table.get(freq or "D", 63)

    assert wrong_month("X") != get_rolling_month("X")
    try:
        _MONTH_CONTRACT.check(wrong_month)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong unknown-freq default.
        pass
    else:
        raise AssertionError("the clause accepted a wrong unknown-freq default")
