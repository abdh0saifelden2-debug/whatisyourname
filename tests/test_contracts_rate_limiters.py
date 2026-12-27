"""R254: twentieth contract -- the two `_rate_limit_sleep` limiters, and their drift risk.

There are **two** per-host rate limiters in the tree:

| | `http_utils._rate_limit_sleep` | `clients/llm_base._rate_limit_sleep` |
|---|---|---|
| signature | `(calls_per_second, host="")` | `(host, calls_per_second=None)` |
| host table | `_HOST_RATE_LIMITS` (SEC 10/s, OpenFIGI 0.4/s ...) | `_LLM_HOST_RATE_LIMITS` (Gemini 0.25/s ...) |
| default when unlisted | the caller's `calls_per_second` | **1.0 hardcoded** |
| state | its own `_last_request_time_by_host` | its own `_last_request_time_by_host` |
| tested | no | a `callable(...)` smoke test only |

**The signatures have OPPOSITE argument order.** Both are one-line sleep rules with the
same body, and the tables do not overlap (`set(lb) & set(hu) == set()`), so they are not
the same rule today -- but a caller who swaps them gets no error, just no rate limiting
(a string host passed where a float is expected raises; a float passed where a host is
expected silently buckets every call under one key).

So this file pins BOTH rules and the *fact* that they are separate, rather than merging
them. The duplication is recorded, not resolved: merging would need one table, one
default policy (config vs 1.0) and a decision about the shared state, and no test
currently depends on either limiter's timing.
"""

from __future__ import annotations

import time

from operator1.clients import llm_base as lb
from operator1.http_utils import _HOST_RATE_LIMITS, _rate_limit_sleep

#: A host in the http_utils table and its published rate.
_HTTP_HOST, _HTTP_RATE = next(iter(_HOST_RATE_LIMITS.items()))

#: The llm_base limiter's signature: (host, calls_per_second=None).
_LLM_HOST = next(iter(lb._LLM_HOST_RATE_LIMITS))


def _reset_http(host: str) -> None:
    from operator1 import http_utils as hu

    hu._last_request_time_by_host.pop(host, None)


def _reset_llm(host: str) -> None:
    lb._last_request_time_by_host.pop(host, None)


def test_the_http_limiter_uses_the_table_rate_for_a_table_host():
    """`_rate_limit_sleep(calls_per_second, host)` -- host is the SECOND argument."""
    _reset_http(_HTTP_HOST)
    t0 = time.monotonic()
    _rate_limit_sleep(0.0001, host=_HTTP_HOST)  # caller rate tiny; table must win
    _rate_limit_sleep(0.0001, host=_HTTP_HOST)
    elapsed = time.monotonic() - t0
    assert elapsed >= 1.0 / _HTTP_RATE - 0.01, (
        f"table host {_HTTP_HOST} should sleep ~{1.0 / _HTTP_RATE:.2f}s, slept {elapsed:.2f}s"
    )


def test_the_http_limiter_returns_without_sleeping_for_an_unlisted_host_at_zero_rate():
    """`effective_rate <= 0` returns early: no sleep, no state change."""
    _reset_http("unlisted.invalid")
    t0 = time.monotonic()
    _rate_limit_sleep(0.0, host="unlisted.invalid")
    assert time.monotonic() - t0 < 0.05


def test_the_llm_limiter_uses_the_llm_table_rate():
    """`_rate_limit_sleep(host, calls_per_second=None)` -- host is the FIRST argument."""
    _reset_llm(_LLM_HOST)
    t0 = time.monotonic()
    lb._rate_limit_sleep(_LLM_HOST)
    lb._rate_limit_sleep(_LLM_HOST)
    elapsed = time.monotonic() - t0
    expected = 1.0 / lb._LLM_HOST_RATE_LIMITS[_LLM_HOST]
    assert elapsed >= expected - 0.01, f"expected ~{expected:.2f}s, slept {elapsed:.2f}s"


def test_the_two_limiters_take_their_arguments_in_opposite_order():
    """The drift risk stated where it cannot be missed: swapping them is silent."""
    import inspect

    http_params = list(inspect.signature(_rate_limit_sleep).parameters)
    llm_params = list(inspect.signature(lb._rate_limit_sleep).parameters)
    assert http_params == ["calls_per_second", "host"], http_params
    assert llm_params == ["host", "calls_per_second"], llm_params
    assert http_params != llm_params, "if this ever matches, the trap is gone: update the doc"


def test_the_two_host_tables_do_not_overlap_today():
    """Measured: they are separate rules, not one rule copied. If they ever overlap, the
    two limiters disagree about the same host's limit and must be reconciled."""
    overlap = set(_HOST_RATE_LIMITS) & set(lb._LLM_HOST_RATE_LIMITS)
    assert overlap == set(), f"hosts limited by BOTH tables: {sorted(overlap)}"


def test_the_two_limiters_keep_separate_state():
    """Each has its own `_last_request_time_by_host`; one limiter's sleep must not
    silence the other for the same host."""
    from operator1 import http_utils as hu

    assert hu._last_request_time_by_host is not lb._last_request_time_by_host
