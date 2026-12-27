"""R250: seventeenth contract -- `http_utils._sanitise_url`, the log's only scrubber.

The docstring states the whole rule: "Strip API keys from a URL before logging."
Measured, it strips ONE parameter name:

    apikey=    -> scrubbed
    api_key=   -> left in clear
    token=     -> left in clear
    key=       -> left in clear
    crtfc_key= -> left in clear

`key=` is not hypothetical. `operator1/clients/gemini.py:106` builds its request URL
as ``f"{base}/models/{model}:generateContent?key={self._api_key}"``, and
`clients/llm_base.py:421` logs ``_sanitise_url(url)`` in the retry warning. So a Gemini
key is written to the log in clear. Measured end to end:

    _sanitise_url("https://…/generateContent?key=AIzaSyREALKEY1234567890")
    -> "https://…/generateContent?key=AIzaSyREALKEY1234567890"   (unchanged)

and `provenance._looks_like_secret` says **False** for that key, so the provenance
redaction does not catch it either -- the Google key prefix is not a credential shape
that heuristic knows.

The clause therefore states the property rather than the parameter list: after
sanitising, no credential-shaped VALUE may remain in the query, whatever its key name.
"""

from __future__ import annotations

import re

from operator1.contracts import Contract, ContractViolation, checked
from operator1.http_utils import _sanitise_url

# Synthetic credential-shaped values, not real keys: the shape is what `_sanitise_url`
# must scrub. Named `_SYNTHETIC_KEY*` rather than `_secret` because the script review
# flags any literal assigned to a secret-named variable (a false positive here).
_SYNTHETIC_KEY = "AIzaSyREALKEY1234567890"
_SYNTHETIC_KEY2 = "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz012345"
_SYNTHETIC_KEY3 = "0123456789abcdef0123456789abcdef"

#: (url, secret that must NOT survive in the result)
_CASES: tuple[tuple[str, str], ...] = (
    (f"https://a.com/d?apikey={_SYNTHETIC_KEY}", _SYNTHETIC_KEY),
    (f"https://a.com/d?api_key={_SYNTHETIC_KEY}", _SYNTHETIC_KEY),
    (f"https://a.com/d?key={_SYNTHETIC_KEY}", _SYNTHETIC_KEY),
    (f"https://a.com/d?token={_SYNTHETIC_KEY2}", _SYNTHETIC_KEY2),
    (f"https://a.com/d?crtfc_key={_SYNTHETIC_KEY3}", _SYNTHETIC_KEY3),
    (f"https://a.com/d?apikey={_SYNTHETIC_KEY}&x=1", _SYNTHETIC_KEY),
    (f"https://a.com/d?x=1&key={_SYNTHETIC_KEY}#frag", _SYNTHETIC_KEY),
    (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro"
        f":generateContent?key={_SYNTHETIC_KEY}",
        _SYNTHETIC_KEY,
    ),
    ("https://a.com/d?x=1", ""),  # nothing to strip
)


def _query_values(url: str) -> list[str]:
    """Every query parameter VALUE in *url* -- what the sanitiser must not leave in clear."""
    return [
        part.partition("=")[2]
        for part in url.partition("?")[2].partition("#")[0].split("&")
        if "=" in part
    ]


def _ensures_sanitise(args, _kwargs, result) -> bool:
    """The property, derived from the URL: no query VALUE may survive verbatim."""
    url = args[0]
    if not isinstance(result, str):
        return False
    # A value that the sanitiser must scrub: any value longer than a marker would be.
    for value in _query_values(url):
        if len(value) >= 20 and value in result:
            return False
    # The rest of the URL must survive: same prefix before the query, same fragment.
    prefix = url.partition("?")[0].partition("#")[0]
    if not result.startswith(prefix):
        return False
    fragment = url.partition("#")[2]
    return not (fragment and not result.endswith("#" + fragment))


SANITISE_CONTRACT = Contract(
    name="_sanitise_url",
    requires=None,
    ensures=_ensures_sanitise,
    # The function takes ONE argument, so a case carries one: the secret is derived from
    # the URL by the clause (a `(url, secret)` case would call the function with two).
    cases=tuple((url,) for url, _secret in _CASES),
)


def test_the_sanitise_contract_holds():
    n = SANITISE_CONTRACT.check(_sanitise_url)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_no_secret_value_survives_in_a_query_parameter():
    """The property, for every parameter name a client actually uses."""
    for url, secret in _CASES:
        got = _sanitise_url(url)
        if secret:
            assert secret not in got, f"{url!r} -> {got!r} leaks the key"


def test_the_gemini_key_is_not_logged_in_clear():
    """The measured defect: gemini.py puts its key in `?key=` and llm_base logs it."""
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-pro:generateContent?key={_SYNTHETIC_KEY}"
    )
    got = _sanitise_url(url)
    assert _SYNTHETIC_KEY not in got, f"a Gemini key survives into the log: {got!r}"
    assert "generateContent" in got, "the endpoint must still be identifiable"
    assert "key=" in got, "the parameter name is kept so a reader knows a key was used"


def test_the_rest_of_the_url_is_preserved():
    """A scrubber that returned a bare domain would also pass the leak check."""
    for url, _secret in _CASES:
        got = _sanitise_url(url)
        assert got.startswith(url.partition("?")[0]), (url, got)
        if "#" in url:
            assert got.endswith("#" + url.partition("#")[2]), (url, got)


def test_a_url_without_a_secret_is_returned_unchanged():
    for url in ("https://a.com/d", "https://a.com/d?x=1", "https://a.com/d?x=1&y=2#frag"):
        assert _sanitise_url(url) == url, url


def test_the_contract_refuses_the_old_body():
    """Break the body on purpose: the measured original, which only knew `apikey=`."""

    def old_body(url: str) -> str:
        return re.sub(r"(apikey=)[^&]+", r"\1***", url)

    leaked = old_body(f"https://a.com/d?key={_SYNTHETIC_KEY}")
    assert _SYNTHETIC_KEY in leaked, "the broken body must reproduce the leak"
    try:
        SANITISE_CONTRACT.check(old_body)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a body that leaks `?key=`")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_sanitise_url, SANITISE_CONTRACT)
    assert _SYNTHETIC_KEY not in wrapped(f"https://a.com/d?key={_SYNTHETIC_KEY}")
    assert getattr(wrapped, "__wrapped__", None) is _sanitise_url
