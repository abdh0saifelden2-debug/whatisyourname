"""R309: seventy-fourth contract -- the request-log accessors.

Two docstrings, one rule each:

* `get_request_log`: "**Return a copy** of the accumulated request log." Measured: the
  returned list is not the module's `_request_log` (mutating it does not change the log);
  it holds the entries that were appended.
* `clear_request_log`: "Reset the request log (useful between test runs)." Measured: after
  the call the log is empty.

The discriminating case is **the copy**: a body returning the live list lets any caller's
`.append()`/`.clear()` silently change the log -- and the flush writes whatever is there.

Note: `flush_request_log` is the file writer (R160's note says it has no production
caller); this contract covers the in-memory accessors only.
"""

from __future__ import annotations

from operator1 import http_utils as hu
from operator1.contracts import Contract, ContractViolation, checked


def _ensures_get_log(_args, _kwargs, result) -> bool:
    if not isinstance(result, list):
        return False
    # the returned list must NOT be the module's live list
    return result is not hu._request_log


GET_LOG_CONTRACT = Contract(
    name="get_request_log",
    requires=None,
    ensures=_ensures_get_log,
    cases=((),),
)


def _ensures_clear_log(_args, _kwargs, result) -> bool:
    """After the call the log is empty and the return is None."""
    return result is None and hu._request_log == []


CLEAR_LOG_CONTRACT = Contract(
    name="clear_request_log",
    requires=None,
    ensures=_ensures_clear_log,
    cases=((),),
)


def test_the_get_log_contract_holds():
    assert GET_LOG_CONTRACT.check(hu.get_request_log) == 1


def test_the_clear_log_contract_holds():
    hu._request_log.append({"url": "x", "status": 200})
    got = hu.clear_request_log()
    assert CLEAR_LOG_CONTRACT.ensures((), {}, got)


def test_the_returned_list_is_a_copy_not_the_live_log():
    """The discriminating case: mutating the result must not change the log."""
    hu.clear_request_log()
    hu._request_log.append({"url": "u", "status": 200})
    got = hu.get_request_log()
    assert got is not hu._request_log
    got.append({"injected": True})
    assert len(hu.get_request_log()) == 1, "the caller's append changed the live log"
    hu.clear_request_log()


def test_it_returns_the_entries_that_were_appended():
    hu.clear_request_log()
    hu._request_log.extend([{"url": "a"}, {"url": "b"}])
    assert hu.get_request_log() == [{"url": "a"}, {"url": "b"}]
    hu.clear_request_log()


def test_clear_empties_the_log():
    hu._request_log.append({"url": "x"})
    hu.clear_request_log()
    assert hu.get_request_log() == []
    assert hu._request_log == []


def test_clear_on_an_empty_log_is_fine():
    hu.clear_request_log()
    hu.clear_request_log()  # must not raise
    assert hu.get_request_log() == []


def test_the_contract_refuses_two_broken_bodies():
    def returns_the_live_list() -> list:
        """The module's own list: a caller's append changes the log."""
        return hu._request_log

    def clear_returns_the_old_entries() -> list:
        """Empties the log but returns something other than None."""
        hu._request_log.clear()
        return [{"stale": True}]

    for broken in (returns_the_live_list, clear_returns_the_old_entries):
        try:
            GET_LOG_CONTRACT.check(broken)
            CLEAR_LOG_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires a clause to REFUSE the broken
            # body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    hu.clear_request_log()
    wrapped = checked(hu.get_request_log, GET_LOG_CONTRACT)
    assert wrapped() == []
    assert getattr(wrapped, "__wrapped__", None) is hu.get_request_log
