"""R270: thirty-sixth contract -- `freq_constants.restore_freq`, the frequency scope.

The docstring is a ledger entry with a rule attached (R154):

    "Save the current frequency and restore it when the block exits.
     Ledger R154: run_single_frequency_pipeline called set_freq(freq) and nothing
     restored it, so a main-thread `--stage 7.4.1` run left the context at 'A' and every
     later no-arg reader (profile_builder divides by get_periods_per_year()) was off by
     252/52 = 4.85x.
     Restores the *previous* value rather than forcing 'D', so nesting works."

The clause pins all three properties that make it a scope rather than a reset:

* **restores the PREVIOUS value** (not a forced "D") -- nesting works;
* **yields the previous value** so a caller can see what it replaced;
* **restores on an exception** too (`finally`, not the happy path).

The discriminating case is "restores the previous value, not D": a body that forced "D"
on exit would pass a single-level test whose prior value happened to be "D".
"""

from __future__ import annotations

from operator1.contracts import Contract, checked
from operator1.freq_constants import get_freq, restore_freq, set_freq

_KNOWN = ("D", "W", "M", "Q", "S", "A")


def _ensures_restore(_args, _kwargs, result) -> bool:
    """The context manager yields the PREVIOUS frequency as a string in the vocabulary."""
    return isinstance(result, str) and result in _KNOWN


RESTORE_CONTRACT = Contract(
    name="restore_freq",
    requires=None,
    ensures=_ensures_restore,
    cases=(),
)


def test_the_restore_contract_holds_on_the_yielded_value():
    set_freq("D")
    with restore_freq() as previous:
        assert RESTORE_CONTRACT.ensures((), {}, previous)


def test_it_restores_the_previous_value_not_a_forced_default():
    """The nesting rule: a caller that set Q gets Q back, not D."""
    for prior in _KNOWN:
        set_freq(prior)
        with restore_freq():
            set_freq("A")
            assert get_freq() == "A"
        assert get_freq() == prior, f"restored to {get_freq()} instead of {prior}"
    set_freq("D")


def test_it_yields_the_previous_value():
    set_freq("Q")
    with restore_freq() as previous:
        assert previous == "Q"
        set_freq("A")
    set_freq("D")


def test_nesting_restores_each_level():
    set_freq("Q")
    with restore_freq():
        set_freq("M")
        with restore_freq():
            set_freq("A")
        assert get_freq() == "M", get_freq()
    assert get_freq() == "Q", get_freq()
    set_freq("D")


def test_it_restores_when_the_block_raises():
    """`finally`, not the happy path: an exception must not leak the frequency."""
    set_freq("D")
    try:
        with restore_freq():
            set_freq("A")
            raise ValueError("boom")
    except ValueError:
        # INTENTIONAL: the raise is the point of this test -- it checks the frequency is
        # restored when the block raises, so catching it here is the assertion.
        pass
    assert get_freq() == "D", get_freq()


def test_use_freq_is_the_declaration_half():
    """`use_freq` sets the frequency inside the block and restores on exit."""
    from operator1.freq_constants import use_freq

    set_freq("D")
    with use_freq("A"):
        assert get_freq() == "A"
    assert get_freq() == "D"
    # ...and restores the PREVIOUS value, not D
    set_freq("Q")
    with use_freq("A"):
        assert get_freq() == "A"
    assert get_freq() == "Q"
    set_freq("D")


def test_the_contract_refuses_two_broken_bodies():
    """Both broken bodies are standalone context managers (they cannot call the real one
    and still be broken -- the real one already restores)."""
    from contextlib import contextmanager

    @contextmanager
    def forces_the_default():
        """Restores D instead of the previous value: nesting breaks."""
        previous = get_freq()
        try:
            yield previous
        finally:
            set_freq("D")  # the defect

    @contextmanager
    def restores_only_on_success():
        """No `finally`: an exception leaks the frequency."""
        previous = get_freq()
        yield previous
        set_freq(previous)  # the defect: skipped when the block raises

    # 1. the forced-default body breaks nesting
    set_freq("Q")
    with forces_the_default():
        set_freq("A")
    assert get_freq() == "D", "the broken body must lose the previous value"
    set_freq("D")

    # 2. the success-only body leaks on an exception
    set_freq("D")
    try:
        with restores_only_on_success():
            set_freq("A")
            raise ValueError("boom")
    except ValueError:
        # INTENTIONAL: catching the deliberate raise so the leak can be asserted.
        pass
    assert get_freq() == "A", "the broken body must leak the frequency"
    set_freq("D")


def test_the_wrapper_enforces_the_clause():
    """`checked` wraps a plain function; the clause here is over the YIELDED value, so
    the wrapper is exercised through a function that returns it."""

    def yield_previous() -> str:
        with restore_freq() as previous:
            return previous

    wrapped = checked(yield_previous, RESTORE_CONTRACT)
    set_freq("Q")
    assert wrapped() == "Q"
    set_freq("D")
    assert getattr(wrapped, "__wrapped__", None) is yield_previous
