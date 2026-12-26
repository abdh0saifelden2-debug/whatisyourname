"""R268: thirty-fourth contract -- `constants.get_date_window`, the lookback window.

The docstring states the rule and the reason the function exists:

    "Return (start, end) date window computed at call time.
     Use this instead of the module-level DATE_START/DATE_END constants when running in
     a long-lived process or service where the date may change between pipeline runs."

So the contract has two parts:

* **`end` is `date.today()` at CALL time**, and `start = end - 365*years` days -- the
  span is exactly `365 * years` (measured: 730 for the default 2, 365 for 1, 0 for 0);
* **it is computed per call**, not frozen at import: the module-level `DATE_START` /
  `DATE_END` are the frozen pair the docstring tells you not to use in a long-lived
  process.

The discriminating case is the frozen-vs-live distinction: a body that returned the
module constants would satisfy "span is 730 days" but would be the very defect the
docstring warns about.
"""

from __future__ import annotations

from datetime import date, timedelta

from operator1.constants import DATE_END, DATE_START, get_date_window
from operator1.contracts import Contract, ContractViolation, checked

_YEARS = (0, 1, 2, 5)


def _ensures_window(args, kwargs, result) -> bool:
    years = args[0] if args else kwargs.get("years", 2)
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    start, end = result
    if not isinstance(start, date) or not isinstance(end, date):
        return False
    # 1. end is today (computed at call time)
    if end != date.today():
        return False
    # 2. start is exactly `365 * years` days before end
    return start == end - timedelta(days=365 * years)


WINDOW_CONTRACT = Contract(
    name="get_date_window",
    requires=None,
    ensures=_ensures_window,
    cases=tuple((y,) for y in _YEARS),
)


def test_the_window_contract_holds():
    assert WINDOW_CONTRACT.check(get_date_window) == len(_YEARS)


def test_the_default_is_a_two_year_lookback_ending_today():
    start, end = get_date_window()
    assert end == date.today()
    assert (end - start).days == 730
    assert get_date_window(2) == (start, end)


def test_the_span_is_exactly_365_times_years():
    for years in (0, 1, 2, 5, 10):
        start, end = get_date_window(years)
        assert (end - start).days == 365 * years, years


def test_zero_years_is_an_empty_window():
    start, end = get_date_window(0)
    assert start == end == date.today()


def test_the_window_is_computed_at_call_time_not_frozen():
    """The docstring's reason: the module constants are frozen at import."""
    start, end = get_date_window()
    # The module pair is frozen; the function's end is today (they coincide on the import
    # day, so the assertion that carries weight is the span/type, checked above).
    assert isinstance(DATE_START, date) and isinstance(DATE_END, date)
    assert end == date.today()
    assert isinstance(start, date)


def test_the_contract_refuses_two_broken_bodies():
    def returns_the_frozen_constants(years=2):
        """The defect the docstring names: the import-time pair, not today's date."""
        return DATE_START, DATE_END

    def off_by_one_span(years=2):
        """`365*years - 1`: a one-day-short lookback."""
        end = date.today()
        return end - timedelta(days=365 * years - 1), end

    # Both bodies are refused: the frozen pair fails the `years=0` case (start must equal
    # end), and the off-by-one span fails every case. Asserted, not assumed.
    for broken in (returns_the_frozen_constants, off_by_one_span):
        try:
            WINDOW_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_date_window, WINDOW_CONTRACT)
    start, end = wrapped(1)
    assert (end - start).days == 365
    assert getattr(wrapped, "__wrapped__", None) is get_date_window
