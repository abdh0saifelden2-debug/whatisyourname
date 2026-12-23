"""R249: sixteenth contract -- `http_utils.inject_api_key`, dead code that is also wrong.

The function's own docstring states the whole rule:

    "Append ``apikey=<key>`` to *url* using the correct separator.
     If the URL already contains a ``?``, append with ``&``; otherwise ``?``."

Measured, it is wrong in three of the five URL shapes a real endpoint can have:

| url                          | produced                                   | correct                     |
|------------------------------|--------------------------------------------|-----------------------------|
| `.../data`                   | `.../data?apikey=KEY`                      | ok                          |
| `.../data?x=1`               | `.../data?x=1&apikey=KEY`                  | ok                          |
| `.../data#section`           | `.../data#section?apikey=KEY`              | `...?apikey=KEY#section`    |
| `.../data?x=1#frag`          | `.../data?x=1#frag&apikey=KEY`             | `...?x=1&apikey=KEY#frag`   |
| `.../data?apikey=old`        | `.../data?apikey=old&apikey=KEY`           | one `apikey`, the new one   |

With a fragment, the key is appended INSIDE the fragment: the browser and every HTTP
client strip `#...` before sending, so the request carries NO key at all and the API
answers 401 while the URL looks correct in a log. First-seen-wins parsing of a repeated
query key means the OLD key wins over the new one in the last row.

**And it has no production caller.** Measured: `grep -rn inject_api_key` finds the
definition, one smoke test that asserts it is callable and checks two separator cases,
and the inventory entry. No client calls it -- `gemini.py` builds its own
`?key=` string, `kr_dart_wrapper.py` passes `params={"crtfc_key": ...}`, and every
other client sets a header. vulture reports it at 60% confidence.

So this row does two things: it pins the rule as a clause (so the function is either
fixed or removed, not left wrong), and it fixes the three shapes. The clause is what a
caller would be entitled to rely on if one appeared.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.http_utils import inject_api_key

_KEY = "KEY"

#: (url, expected). The expected side IS the rule: `apikey` must be a QUERY parameter.
_CASES: tuple[tuple[str, str], ...] = (
    ("https://api.example.com/v1/data", "https://api.example.com/v1/data?apikey=KEY"),
    (
        "https://api.example.com/v1/data?x=1",
        "https://api.example.com/v1/data?x=1&apikey=KEY",
    ),
    (
        "https://api.example.com/v1/data#section",
        "https://api.example.com/v1/data?apikey=KEY#section",
    ),
    (
        "https://api.example.com/v1/data?x=1#frag",
        "https://api.example.com/v1/data?x=1&apikey=KEY#frag",
    ),
    (
        "https://api.example.com/v1/data?apikey=old",
        "https://api.example.com/v1/data?apikey=KEY",
    ),
    (
        "https://api.example.com/v1/data?apikey=old&x=1",
        "https://api.example.com/v1/data?x=1&apikey=KEY",
    ),
    (
        "https://api.example.com/v1/data?x=1&apikey=old#frag",
        "https://api.example.com/v1/data?x=1&apikey=KEY#frag",
    ),
)


def _ensures_inject(args, kwargs, result) -> bool:
    """`apikey` must be a query parameter, before any fragment, and appear exactly once."""
    key = args[1] if len(args) > 1 else kwargs.get("api_key", "")
    if not isinstance(result, str):
        return False
    # The host/path prefix must survive: only the query is rewritten.
    prefix = args[0].partition("#")[0].partition("?")[0]
    if not result.startswith(prefix):
        return False
    before_fragment, _hash, _fragment = result.partition("#")
    query = before_fragment.partition("?")[2]
    parts = [p for p in query.split("&") if p]
    apikey_parts = [p for p in parts if p.startswith("apikey=")]
    # exactly one apikey, and it is in the query (not in the fragment)
    if len(apikey_parts) != 1:
        return False
    if "apikey=" in result.partition("#")[2]:
        return False
    # the key value is the one passed in
    return apikey_parts[0] == f"apikey={key}"


INJECT_CONTRACT = Contract(
    name="inject_api_key",
    requires=None,
    ensures=_ensures_inject,
    cases=tuple((url, _KEY) for url, _e in _CASES),
)


def test_the_inject_contract_holds():
    n = INJECT_CONTRACT.check(inject_api_key)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_the_expected_side_of_every_case_is_satisfied():
    for url, expected in _CASES:
        assert inject_api_key(url, _KEY) == expected, url


def test_the_key_is_never_appended_inside_a_fragment():
    """The main defect: with a fragment the key was stripped with it and the API
    answered 401 while the logged URL looked correct."""
    for url in (
        "https://api.example.com/v1/data#section",
        "https://api.example.com/v1/data?x=1#frag",
        "https://api.example.com/v1/data?apikey=old#frag",
    ):
        got = inject_api_key(url, _KEY)
        before, _h, fragment = got.partition("#")
        assert "apikey=" in before, f"{url!r} -> {got!r} puts the key inside the fragment"
        assert "apikey=" not in fragment, got


def test_the_old_key_is_replaced_not_appended_after():
    """`?apikey=old&apikey=new` sends the OLD key: parsers take the first occurrence."""
    for url in (
        "https://api.example.com/v1/data?apikey=old",
        "https://api.example.com/v1/data?apikey=old&x=1",
    ):
        got = inject_api_key(url, "NEW")
        assert got.count("apikey=") == 1, got
        assert "apikey=NEW" in got, got
        assert "old" not in got, got


def test_the_rest_of_the_url_is_preserved():
    for url in (
        "https://api.example.com/v1/data?x=1",
        "https://api.example.com/v1/data?x=1&y=2",
        "https://api.example.com/v1/data?x=1#frag",
    ):
        got = inject_api_key(url, _KEY)
        assert got.startswith("https://api.example.com/v1/data?"), got
        for part in ("x=1", "y=2", "frag"):
            if part in url:
                assert part in got, (url, got)


def test_the_contract_refuses_the_old_body():
    """Break the body on purpose: the measured original, which put the key in the fragment."""

    def old_body(url: str, api_key: str) -> str:
        sep = "&" if "?" in url else "?"
        return f"{url}{sep}apikey={api_key}"

    assert old_body("https://api.example.com/v1/data#section", _KEY).endswith(
        "#section?apikey=KEY"
    ), "the broken body must reproduce the fragment defect"
    try:
        INJECT_CONTRACT.check(old_body)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted the body that put the key in the fragment")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(inject_api_key, INJECT_CONTRACT)
    assert wrapped("https://api.example.com/v1/data#frag", _KEY).endswith("#frag")
    assert getattr(wrapped, "__wrapped__", None) is inject_api_key
