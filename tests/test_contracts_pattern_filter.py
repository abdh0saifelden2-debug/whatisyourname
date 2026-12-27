"""R294: fifty-ninth contract -- `logging_setup._PatternFilter`, the filter `suppress` installs.

The class docstring states its rule:

    "Drop records whose message matches any of the compiled patterns.
     Adapted from Qlib's ``LogFilter``. A filter is the right mechanism rather than a level
     change: these messages are useful elsewhere, just not in the block that is being
     debugged."

`logging.Filter.filter(record)` returns a **bool**: `False` DROPS the record, `True` keeps
it. So the rule is inverted from what the phrase "drop matching" suggests:

* a message matching ANY pattern -> `filter` returns **False** (dropped);
* a message matching none -> **True** (kept);
* an empty pattern list -> **True** for everything;
* matching is `re.search` (a substring), not a full match, and it is applied to
  `record.getMessage()` -- the FORMATTED message, so args are interpolated first.

The discriminating case is **the return value's polarity**: a body returning `True` for a
match passes "the filter ran" and lets the noisy record through (the exact inverse of
what `suppress` needs).
"""

from __future__ import annotations

import logging
import re

from operator1.contracts import Contract, ContractViolation, checked
from operator1.logging_setup import _PatternFilter


def _record(msg: str, args: tuple = ()) -> logging.LogRecord:
    return logging.LogRecord("n", logging.INFO, __file__, 1, msg, args, None)


def _filter(pattern: str) -> _PatternFilter:
    return _PatternFilter([re.compile(pattern)])


def _ensures_filter(args, _kwargs, result) -> bool:
    """Find the filter and the record by TYPE.

    `check(_PatternFilter.filter)` passes `(self, record)`; `checked(bound_method)`
    passes `(record,)` only. Indexing `args[1]` assumed the unbound form and raised
    IndexError on the wrapper (measured).
    """
    record = next(a for a in args if isinstance(a, logging.LogRecord))
    flt = next(a for a in args if isinstance(a, _PatternFilter))
    patterns = flt._patterns
    message = record.getMessage()
    # a match means the record is DROPPED: filter() must return False
    matches = any(p.search(message) for p in patterns)
    if not isinstance(result, bool):
        return False
    return result is (not matches)


FILTER_CONTRACT = Contract(
    name="_PatternFilter.filter",
    requires=None,
    ensures=_ensures_filter,
    cases=(
        (_filter(r"noisy"), _record("a noisy line")),
        (_filter(r"noisy"), _record("a clean line")),
        (_PatternFilter([]), _record("anything")),
        (_filter(r"^HMM fit:"), _record("HMM fit: x")),
        (_filter(r"^HMM fit:"), _record("prefix HMM fit: x")),
    ),
)


def test_the_filter_contract_holds():
    assert FILTER_CONTRACT.check(_PatternFilter.filter) == len(FILTER_CONTRACT.cases)


def test_a_matching_record_returns_false_so_it_is_dropped():
    """The polarity: `False` is the drop signal in logging.Filter.filter."""
    assert _filter(r"noisy").filter(_record("a noisy line")) is False


def test_a_non_matching_record_returns_true():
    assert _filter(r"noisy").filter(_record("a clean line")) is True


def test_an_empty_pattern_list_keeps_everything():
    f = _PatternFilter([])
    assert f.filter(_record("anything")) is True


def test_matching_is_a_search_not_a_full_match():
    """`^` anchors: 'HMM fit: x' matches, a prefixed line does not."""
    f = _filter(r"^HMM fit:")
    assert f.filter(_record("HMM fit: x")) is False
    assert f.filter(_record("prefix HMM fit: x")) is True


def test_the_message_is_the_formatted_one_with_args_interpolated():
    """`record.getMessage()` formats args first: the pattern sees the values, not `%d`."""
    f = _filter(r"42")
    assert f.filter(_record("value %d", (42,))) is False
    assert f.filter(_record("value %d", (7,))) is True


def test_any_of_several_patterns_drops_the_record():
    f = _PatternFilter([re.compile(r"alpha"), re.compile(r"beta")])
    assert f.filter(_record("alpha line")) is False
    assert f.filter(_record("beta line")) is False
    assert f.filter(_record("gamma line")) is True


def test_the_contract_refuses_two_broken_bodies():
    def inverted_polarity(record: logging.LogRecord) -> bool:
        """Returns True on a match: the noisy record is kept, the inverse of the rule."""
        return any(p.search(record.getMessage()) for p in [re.compile(r"noisy")])

    def full_match_only(record: logging.LogRecord) -> bool:
        """`fullmatch` instead of `search`: a mid-message pattern never fires."""
        return not any(p.fullmatch(record.getMessage()) for p in [re.compile(r"noisy")])

    for broken in (inverted_polarity, full_match_only):
        try:
            FILTER_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    """Wrap the UNBOUND class method and pass `(self, record)`.

    `checked(bound_method)` sees only `(record,)`, so the clause cannot reach the
    patterns (measured: StopIteration). The unbound call keeps self in the args.
    """
    f = _filter(r"noisy")
    wrapped = checked(_PatternFilter.filter, FILTER_CONTRACT)
    assert wrapped(f, _record("a noisy line")) is False
    assert wrapped(f, _record("a clean line")) is True
    assert getattr(wrapped, "__wrapped__", None) is not None
