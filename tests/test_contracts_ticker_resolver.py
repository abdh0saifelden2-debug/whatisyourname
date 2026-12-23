"""R242: ninth contract -- `ticker_resolver.split_suffix`, and a docstring that understates.

The rule has TWO conditions, and the docstring only states the first:

    "Only the LAST dot separates the suffix, because symbols can legitimately contain
     dots (`BRK.B`) while a Yahoo suffix is always the final `.<letters>` group."

That is true, and it is not the whole rule. The second condition is the one that keeps a
symbol intact: **the split only happens when the suffix is one the config maps to a
venue**. The source comment says so -- `BRK.B` was once mangled into `("BRK", ".B")` --
but the docstring above it never does. So a reader of the docstring would expect
`BRK.B.US` to split at `.US` (last dot, letters group); the code leaves it whole,
because `.US` is NOT in `config/ticker_suffixes.yml` (US tickers carry no Yahoo suffix).

Leaving it whole is the safe direction -- the caller then falls through to yfinance
rather than sending a truncated symbol to a venue lookup -- so this is a
documentation-agreement defect, not a wrong answer. The clause states the real rule and
the test below records the gap between the two conditions.
"""

from __future__ import annotations

from operator1.clients.ticker_resolver import _KNOWN_SUFFIXES, split_suffix
from operator1.contracts import Contract, ContractViolation, checked

_KNOWN = _KNOWN_SUFFIXES()

#: ticker -> (head, suffix). The expected side IS the rule, both conditions.
_CASES: tuple[tuple[str, tuple[str, str]], ...] = (
    ("AAPL", ("AAPL", "")),
    ("7203.T", ("7203", ".T")),
    ("NESN.SW", ("NESN", ".SW")),
    ("0700.HK", ("0700", ".HK")),
    ("BRK.B", ("BRK.B", "")),  # not a known suffix: whole, by design
    ("BRK.B.US", ("BRK.B.US", "")),  # .US is not in the map either
    ("a.b.c", ("A.B.C", "")),
    ("  aapl  ", ("AAPL", "")),  # stripped and uppercased
    ("", ("", "")),
    ("shr.us", ("SHR.US", "")),  # .US again, different shape
    ("ABC.T", ("ABC", ".T")),
    # The discriminating case: two dots, and only the LAST one carries a known suffix.
    # Without this row the "split on the FIRST dot" broken body passed the clause
    # (measured), because every other multi-dot case has an unknown tail.
    ("A.B.T", ("A.B", ".T")),
)


def _ensures_split(args, kwargs, result) -> bool:
    ticker = args[0] or ""
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    head, suffix = result
    if not isinstance(head, str) or not isinstance(suffix, str):
        return False
    t = ticker.strip().upper()
    # 1. No dot, or an unknown suffix: the ticker is returned whole and upper-cased.
    if "." not in t:
        return result == (t, "")
    # 2. A dot: split ONLY on the last dot and ONLY when that suffix is in the map.
    right_head, _dot, tail = t.rpartition(".")
    candidate = f".{tail}"
    if candidate in _KNOWN:
        return result == (right_head, candidate)
    return result == (t, "")
    # (A third property -- `head + suffix == t` whenever a split happened -- is asserted
    # by `test_a_split_never_changes_the_symbol` rather than in the clause, so `ensures`
    # stays a pure predicate over `(args, kwargs, result)`.)


SPLIT_SUFFIX_CONTRACT = Contract(
    name="split_suffix",
    requires=None,
    ensures=_ensures_split,
    cases=tuple((t,) for t, _e in _CASES),
)


def test_the_split_suffix_contract_holds():
    n = SPLIT_SUFFIX_CONTRACT.check(split_suffix)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_the_expected_side_of_every_case_is_satisfied():
    for ticker, expected in _CASES:
        assert split_suffix(ticker) == expected, ticker


def test_a_split_never_changes_the_symbol():
    """`head + suffix` must reconstruct the (normalised) ticker, or a venue lookup would
    be sent a symbol the user never typed."""
    for ticker in ("7203.T", "NESN.SW", "0700.HK", "ABC.T"):
        head, suffix = split_suffix(ticker)
        assert head + suffix == ticker, (ticker, head, suffix)


def test_only_the_last_dot_splits():
    """`BRK.B` has a dot; only the last one can carry a suffix, and here it is unknown."""
    assert split_suffix("BRK.B") == ("BRK.B", "")
    assert split_suffix("A.B.T") == ("A.B", ".T")


def test_an_unknown_suffix_leaves_the_ticker_whole():
    """The safe direction: fall through to yfinance rather than send a truncated symbol."""
    for ticker in ("BRK.B", "X.Y", "AAPL.US", "ABC.ZZ"):
        assert split_suffix(ticker)[1] == "", ticker


def test_the_contract_refuses_two_broken_bodies():
    def splits_on_any_final_group(ticker: str) -> tuple[str, str]:
        """The historical bug: `.B` became a suffix and BRK.B lost its class."""
        t = (ticker or "").strip().upper()
        if "." not in t:
            return t, ""
        head, _dot, tail = t.rpartition(".")
        return head, f".{tail}"

    def splits_on_the_first_dot(ticker: str) -> tuple[str, str]:
        """Wrong dot: `A.B.T` would give ("A", ".B.T")."""
        t = (ticker or "").strip().upper()
        if "." not in t:
            return t, ""
        head, _dot, tail = t.partition(".")
        candidate = f".{tail}"
        return (head, candidate) if candidate in _KNOWN else (t, "")

    for broken in (splits_on_any_final_group, splits_on_the_first_dot):
        try:
            SPLIT_SUFFIX_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_rust_and_python_paths_agree():
    import pytest

    pytest.importorskip("op1_core")
    import sys

    from operator1.clients import ticker_resolver as tr

    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [tr.split_suffix(t) for t, _e in _CASES]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved
    rs = [tr.split_suffix(t) for t, _e in _CASES]
    assert py == rs


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(split_suffix, SPLIT_SUFFIX_CONTRACT)
    assert wrapped("7203.T") == ("7203", ".T")
    assert getattr(wrapped, "__wrapped__", None) is split_suffix
