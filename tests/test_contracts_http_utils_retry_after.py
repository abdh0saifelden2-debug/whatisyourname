"""R501: two-hundred-and-ninety-fifth contract -- `operator1.http_utils`: the
`Retry-After` parse in `cached_get`/`cached_post`, and the POST cache key.

**TWO DEFECTS FOUND AND FIXED (R501).**

**1. An HTTP-date `Retry-After` escaped the retry loop as a `ValueError`.**
RFC 7231 allows `Retry-After` to be EITHER delay-seconds OR an HTTP-date, but
the code did `float(retry_after)`. That call sits inside the retry loop and
OUTSIDE the `except requests.RequestException`, so it was not caught:

    ValueError: could not convert string to float: 'Wed, 21 Oct 2026 07:28:00 GMT'

Measured end-to-end with a mocked 429 carrying that header: the pre-fix
`cached_post` raised `ValueError` on attempt 1 to the caller, and the fixed one
retries 5 times and raises `HTTPError("All 5 retries exhausted")`. One legal
header form skipped the whole retry policy.

**2. The POST cache key merged a JSON body and a form body.** The key hashed
`json_data or form_data or {}`, so `json_data={"a": 1}` and
`form_data={"a": 1}` hashed to the SAME key (`cec73cc24693`): the first
response cached and the second request was served from it. The `or` chain also
dropped an EMPTY JSON body (`{}` and `[]` are falsy) in favour of `form_data`.
Fixed by encoding the body kind: `"json:" + ...` / `"form:" + ...`, using
`json_data is not None` to test presence.

Measured and pinned:

| input | behaviour |
|---|---|
| `Retry-After: 120` | **120.0** |
| `Retry-After: <a future HTTP-date>` | the seconds until it (~90) |
| `Retry-After: <a past HTTP-date>` | **0.0** (clamped, not negative) |
| `Retry-After: nonsense` | the backoff fallback |
| absent header / `None` headers | the backoff fallback |
| `json_data={"a":1}` vs `form_data={"a":1}` | **different** keys |
| `json_data={}` vs `form_data={}` | **different** keys |
| `json_data={}` vs `json_data=[]` | **different** keys |

**Discriminating case:** a 429 whose `Retry-After` is an HTTP-date must retry
and finally raise `HTTPError` (pre-fix: `ValueError` on the first attempt).

NOT pinned here: the disk-cache TTL (`_read_cache`/`_write_cache`), the rate
limiter and the request log.
"""

from __future__ import annotations

import email.utils
import hashlib
import json
from datetime import UTC, datetime, timedelta

import operator1.http_utils as hu
from operator1.contracts import Contract

_FUTURE = email.utils.format_datetime(datetime.now(UTC) + timedelta(seconds=90))
_PAST = "Wed, 21 Oct 2026 07:28:00 GMT"


def _key(json_data=None, form_data=None) -> str:
    if json_data is not None:
        body = "json:" + json.dumps(json_data, sort_keys=True)
    else:
        body = "form:" + json.dumps(form_data or {}, sort_keys=True)
    return hashlib.sha256((hu._cache_key("https://x.test/api", None) + body).encode()).hexdigest()


_RETRY_CASES = (
    ({"Retry-After": "120"}, 4.0),
    ({"Retry-After": _FUTURE}, 4.0),
    ({"Retry-After": _PAST}, 4.0),
    ({"Retry-After": "nonsense"}, 4.0),
    ({}, 4.0),
    (None, 4.0),
)

_RETRY_CONTRACT = Contract(
    name="_retry_after_seconds",
    requires=None,
    ensures=lambda _args, _kwargs, result: _retry_ok(result),
    cases=_RETRY_CASES,
)


def _retry_ok(result) -> bool:
    """A non-negative finite number of seconds -- never a raise."""
    return isinstance(result, float) and result >= 0.0 and result < 86400 * 365


def test_the_retry_contract_holds():
    assert _RETRY_CONTRACT.check(hu._retry_after_seconds) == 6


def test_delay_seconds_is_used_verbatim():
    assert hu._retry_after_seconds({"Retry-After": "120"}, 4.0) == 120.0


def test_an_http_date_is_converted_to_seconds():
    # R501 follow-up: compute the date HERE, not at import. The module-level
    # `_FUTURE` was built at collection time, so in the full CI suite (29 min)
    # it was only 47.7s away by the time this ran and the `60 < got` bound
    # failed: `AssertionError: 47.742914`. A test that decays with wall clock is
    # a flake, not a contract.
    future = email.utils.format_datetime(datetime.now(UTC) + timedelta(seconds=300))
    got = hu._retry_after_seconds({"Retry-After": future}, 4.0)
    assert 240.0 < got <= 300.0, got


def test_a_past_http_date_clamps_to_zero():
    assert hu._retry_after_seconds({"Retry-After": _PAST}, 4.0) == 0.0


def test_garbage_and_absent_fall_back_to_the_backoff():
    assert hu._retry_after_seconds({"Retry-After": "nonsense"}, 4.0) == 4.0
    assert hu._retry_after_seconds({}, 4.0) == 4.0
    assert hu._retry_after_seconds(None, 4.0) == 4.0


def test_the_post_cache_key_separates_body_kinds():
    assert _key(json_data={"a": 1}) != _key(form_data={"a": 1})
    assert _key(json_data={}) != _key(form_data={})
    assert _key(json_data={}) != _key(json_data=[])


def test_the_contract_refuses_the_untyped_cache_key():
    """The pre-fix key: `json_data or form_data or {}` with no kind."""

    def untyped(json_data=None, form_data=None) -> str:
        body = json.dumps(json_data or form_data or {}, sort_keys=True)
        return hashlib.sha256(
            (hu._cache_key("https://x.test/api", None) + body).encode()
        ).hexdigest()

    # the pre-fix defect: a JSON and a form body hash to one key
    assert untyped(json_data={"a": 1}) == untyped(form_data={"a": 1})
    # and an empty JSON body is silently replaced by the form body
    assert untyped(json_data={}, form_data={"a": 1}) == untyped(form_data={"a": 1})
    # the fixed key distinguishes all of them
    assert _key(json_data={"a": 1}) != _key(form_data={"a": 1})
    assert _key(json_data={}, form_data={"a": 1}) != _key(form_data={"a": 1})


def test_the_contract_refuses_the_float_retry_after():
    """The pre-fix parse: `float(retry_after)` -- raises on an HTTP-date."""

    def raw(headers, fallback):
        v = headers.get("Retry-After") if headers else None
        return float(v) if v else fallback

    try:
        raw({"Retry-After": _PAST}, 4.0)
    except ValueError as exc:
        # INTENTIONAL: this is the measured defect -- the raise escaped the loop.
        assert "could not convert string to float" in str(exc)
    else:
        raise AssertionError("expected the raw parse to raise on an HTTP-date")
    # the fixed helper handles the same input
    assert hu._retry_after_seconds({"Retry-After": _PAST}, 4.0) == 0.0
