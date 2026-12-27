"""R231: the first contract, and the falsification Rattle says a contract needs.

This file converts `json_safe.safe_float`'s rule from prose in a docstring into a clause
that a wrong answer fails. The adapter is `operator1/contracts.py`; the discipline comes
from `anthropics/rattle`, whose guide states both halves:

    "Rattle functions are annotated with `requires` and `ensures` contracts"
    "A contract can be too weak and still prove. Cover each case of the result and the new
     state, then break the body on purpose and check that the build refuses it."

The last test in this file is that second sentence executed: it replaces the function with
a deliberately wrong one and requires the contract to catch it. A contract that cannot fail
is the same defect as a guard that cannot fail (R221), which is why it is tested here
rather than trusted.
"""

from __future__ import annotations

import math

import operator1.json_safe as json_safe
from operator1.contracts import Contract, ContractViolation, checked
from operator1.json_safe import SAFE_FLOAT_DECIMALS, safe_float

# ---------------------------------------------------------------------------
# safe_float's rule, as a clause
#
# requires: nothing. Every input is answered -- that is the point of a "JSON-safe"
#   coercion: whatever the pipeline hands it (None, NaN, ±Inf, a string, a numpy scalar,
#   a bool) it must produce a value json.dumps will accept.
# ensures: the result is either None, or a float that is finite and is the input rounded
#   to the requested decimals. "None" is the whole answer for everything not usable as a
#   finite number, and it is the single behaviour all five former copies agreed on.
# ---------------------------------------------------------------------------

_CASES: tuple[object, ...] = (
    None,
    float("nan"),
    float("inf"),
    float("-inf"),
    "",
    "abc",
    "1.23456789",
    1.23456789,
    0.123456789012345678,
    0,
    -2.5,
    True,
    "0x10",
)


def _ensures_safe_float(args, kwargs, result) -> bool:
    """None, or a finite float equal to ``round(float(val), decimals)``."""
    val = args[0] if args else None
    decimals = kwargs.get("decimals", SAFE_FLOAT_DECIMALS)
    if result is None:
        # None is the answer for every input that is not a usable finite number. It must
        # NOT be the answer for an input that IS one -- that would silently drop data.
        try:
            f = float(val)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return True
        return bool(math.isnan(f) or math.isinf(f))
    if not isinstance(result, float) or not math.isfinite(result):
        return False
    try:
        f = float(val)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    expected = f if decimals is None else round(f, decimals)
    return result == expected


SAFE_FLOAT_CONTRACT = Contract(
    name="safe_float",
    requires=None,
    ensures=_ensures_safe_float,
    cases=_CASES,
)


def test_the_contract_holds_for_every_case():
    """The clause, checked against the case table."""
    checked_count = SAFE_FLOAT_CONTRACT.check(safe_float)
    assert checked_count == len(_CASES), (
        f"only {checked_count} of {len(_CASES)} cases were in contract -- a `requires` "
        "that skips cases would make this contract weaker than it claims"
    )


def test_the_contract_holds_for_other_decimal_counts():
    """`decimals` is part of the rule, so it is covered rather than assumed."""
    for d in (0, 2, 6, 10, None):
        got = safe_float(1.23456789012, decimals=d)
        assert _ensures_safe_float((1.23456789012,), {"decimals": d}, got), f"decimals={d}"


def test_none_is_returned_only_when_the_input_is_not_a_finite_number():
    """The discriminating half of the clause, stated on its own.

    "Returns None" is easy to satisfy by returning None always; this is the direction
    that a wrong body cannot fake.
    """
    for usable in (0, 1, -2.5, "1.23456789", True):
        assert safe_float(usable) is not None, f"{usable!r} is a usable number"
    for unusable in (None, float("nan"), float("inf"), "", "abc"):
        assert safe_float(unusable) is None, f"{unusable!r} is not"


def test_the_contract_refuses_a_broken_body():
    """Rattle's rule: break the body on purpose and require the contract to catch it.

    This is the test that makes the clause worth having. Each of these bodies is a wrong
    `safe_float`; if the contract accepts any of them it is too weak, which is exactly the
    failure mode Rattle's guide warns about.
    """

    def returns_none_when_the_number_is_usable(val, *, decimals=SAFE_FLOAT_DECIMALS):
        """Drops every value: silently loses data."""
        return None

    def returns_nan(val, *, decimals=SAFE_FLOAT_DECIMALS):
        """The very thing "JSON-safe" exists to prevent."""
        return float("nan")

    def returns_raw_precision(val, *, decimals=SAFE_FLOAT_DECIMALS):
        """R106's bug: full float repr in the shipped profile JSON."""
        if val is None:
            return None
        try:
            f = float(val)
        except (TypeError, ValueError):
            return None
        return None if math.isnan(f) or math.isinf(f) else f

    def raises_on_a_string(val, *, decimals=SAFE_FLOAT_DECIMALS):
        """The previous copy behaviour: a string input reaches float() the caller needed."""
        if isinstance(val, str):
            raise ValueError("not a number")
        return safe_float(val, decimals=decimals)

    for broken in (
        returns_none_when_the_number_is_usable,
        returns_nan,
        returns_raw_precision,
        raises_on_a_string,
    ):
        try:
            SAFE_FLOAT_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(
            f"the contract accepted a broken body: {broken.__name__}. "
            "A clause that cannot fail is not a clause."
        )


def test_the_wrapper_enforces_the_clause_on_inputs_outside_the_table():
    """`checked` is for enforcement at a call site the table never sees."""
    wrapped = checked(safe_float, SAFE_FLOAT_CONTRACT)
    assert wrapped(1.23456789) == 1.234568
    assert wrapped(None) is None
    assert getattr(wrapped, "__wrapped__", None) is safe_float
    # The bare function is what production uses: the contract documents and tests the
    # rule, it does not tax every call.
    assert json_safe.safe_float is safe_float


def test_a_violation_is_catchable_as_both_a_package_error_and_an_assertion():
    """CI caught this: `ContractViolation` was a bare AssertionError, so the repo-wide
    guard in `tests/test_errors_root.py` rejected it (every error class must descend from
    `Operator1Error`). It inherits both -- a violation IS an assertion failing, and it must
    also be catchable as a package error. Pinned here so a re-parent cannot drop either."""
    from operator1.errors import Operator1Error

    assert issubclass(ContractViolation, Operator1Error)
    assert issubclass(ContractViolation, AssertionError)
    assert ContractViolation.subsystem == "core"
