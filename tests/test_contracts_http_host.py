"""R252: nineteenth contract -- `http_utils._extract_host`, the rate limiter's bucket key.

The docstring is one line: "Extract the hostname from a URL for per-host rate limiting."
That one line carries a rule with a consequence: the returned string is the **bucket
key** in `_HOST_RATE_LIMITS`, whose entries are the real published API limits
(`data.sec.gov` 10/s, `api.openfigi.com` 0.4/s, `opendart.fss.or.kr` 1/s ...).

So the contract has two halves:

* a real URL yields its hostname, **lowercased** (`urlparse` does that), without a port,
  without userinfo -- because the table's keys are bare lowercase hosts, and a bucket
  named `DATA.SEC.GOV` or `data.sec.gov:443` would MISS the table and fall back to the
  global default;
* a string that is not a URL yields `"unknown"` rather than raising -- the function is
  on the path of every request.

The discriminating case is the miss: a hostname that does not match the table entry
means the per-host limit silently does not apply, and the client hits the API at the
global rate.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.http_utils import _HOST_RATE_LIMITS, _extract_host

_CASES: tuple[tuple[str, str], ...] = (
    ("https://data.sec.gov/api/x", "data.sec.gov"),
    ("https://DATA.SEC.GOV/api/x", "data.sec.gov"),
    ("http://data.sec.gov:8080/x", "data.sec.gov"),
    ("https://user:pw@a.com/x", "a.com"),
    ("ftp://a.com/x", "a.com"),
    ("data.sec.gov/x", "unknown"),  # no scheme: urlparse sees no hostname
    ("", "unknown"),
    ("not a url", "unknown"),
    ("https://api.openfigi.com/v3/mapping", "api.openfigi.com"),
)


def _ensures_extract_host(args, kwargs, result) -> bool:
    url = args[0]
    if not isinstance(result, str) or not result:
        return False
    # A hostname is lowercase and carries no port, no userinfo, no scheme.
    if result != result.lower():
        return False
    for bad in ("://", "@", ":", "/"):
        if bad in result:
            return False
    # A table key must be produced verbatim for a table URL, or the limit never applies.
    return all(not (f"://{key}/" in url.lower() and result != key) for key in _HOST_RATE_LIMITS)


EXTRACT_HOST_CONTRACT = Contract(
    name="_extract_host",
    requires=None,
    ensures=_ensures_extract_host,
    cases=tuple((url,) for url, _e in _CASES),
)


def test_the_extract_host_contract_holds():
    assert EXTRACT_HOST_CONTRACT.check(_extract_host) == len(_CASES)


def test_the_expected_side_of_every_case_is_satisfied():
    for url, expected in _CASES:
        assert _extract_host(url) == expected, url


def test_a_rate_limited_host_is_recognised_verbatim():
    """The consequence: the bucket key must match the table's key exactly."""
    for key in _HOST_RATE_LIMITS:
        got = _extract_host(f"https://{key}/some/path")
        assert got == key, f"{key} -> {got}: the per-host limit would not apply"
        assert got in _HOST_RATE_LIMITS


def test_the_hostname_is_lowercased_and_stripped_of_port_and_userinfo():
    for url in (
        "https://DATA.SEC.GOV/api",
        "http://data.sec.gov:8080/x",
        "https://user:pw@data.sec.gov/x",
    ):
        assert _extract_host(url) == "data.sec.gov", url


def test_a_non_url_is_unknown_not_an_error():
    for junk in ("", "not a url", "data.sec.gov/x", "::::"):
        assert _extract_host(junk) == "unknown", junk


def test_the_contract_refuses_two_broken_bodies():
    def keeps_the_port(url: str) -> str:
        """`data.sec.gov:8080` misses the table entry entirely."""
        from urllib.parse import urlparse

        return urlparse(url).netloc or "unknown"

    def buckets_by_full_url(url: str) -> str:
        """A per-URL bucket means no per-host limit at all."""
        return url

    for broken in (keeps_the_port, buckets_by_full_url):
        try:
            EXTRACT_HOST_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_extract_host, EXTRACT_HOST_CONTRACT)
    assert wrapped("https://data.sec.gov/x") == "data.sec.gov"
    assert getattr(wrapped, "__wrapped__", None) is _extract_host
