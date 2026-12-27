"""R236: fifth contract -- `provenance._looks_like_secret`, the redaction gate.

This is a heuristic with a security job: everything it says True about gets replaced
by `<redacted>` in the persisted, append-only provenance JSONL, and everything it says
False about is written down verbatim. So the two directions have opposite costs --
a false True loses a tool name from the record, a false False writes a credential
to disk in a file that is never rotated.

The clause states the published rule rather than echoing the body:

* shorter than 32 characters, or containing a space -> not a credential
* starting with `-`, `/`, `.` or containing `://` -> a path or URL, not a credential
* otherwise: a credential when it mixes upper and lower case, or carries a digit

The falsification test rebuilds the two regressions: a body that redacts nothing
(credentials land in the log) and one that redacts everything (the log becomes
useless), plus the specific case where a URL with a token in the query is a path.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.monitoring.provenance import _looks_like_secret

_LONG_MIXED = "AbCdEfGhIjKlMnOpQrStUvWxYz012345"
_LONG_DIGITS = "0123456789012345678901234567890123456789"

#: (token, expected). The expected side IS the rule.
_CASES: tuple[tuple[object, bool], ...] = (
    # Too short, whatever else it looks like.
    ("", False),
    ("abc", False),
    ("AbCdEfGh", False),
    ("a" * 31, False),
    # Contains a space: a command line fragment, not a bare credential.
    (f"{_LONG_MIXED} extra", False),
    ("my key " + _LONG_MIXED, False),
    # A path or a url is not a credential, however long and mixed-case.
    ("/home/user/very/long/path/that/is/longer/than/32/chars", False),
    ("./relative/path/that/is/longer/than/32/chars", False),
    ("--flag=value/that/is/longer/than/32/characters", False),
    ("https://example.com/a/b/c/d/e/f/g/h/i/j/k", False),
    ("postgres://user:pass@host/database/name/here", False),
    # Long, no space, no path prefix: the heuristic decides on character classes.
    (_LONG_MIXED, True),
    (_LONG_DIGITS, True),
    ("a" * 40, False),  # all lowercase letters: no case mix, no digit
    ("A" * 40, False),  # all uppercase letters
    ("abcdefghijklmnopqrstuvwxyz123456", True),  # lowercase + digit
)


def _ensures_looks_like_secret(args, kwargs, result) -> bool:
    token = args[0]
    if not isinstance(result, bool):
        return False
    if not isinstance(token, str):
        return False
    if len(token) < 32 or " " in token:
        return result is False
    if token.startswith(("-", "/", ".")) or "://" in token:
        return result is False
    mixed_case = any(c.isupper() for c in token) and any(c.islower() for c in token)
    has_digit = any(c.isdigit() for c in token)
    return result is (mixed_case or has_digit)


LOOKS_LIKE_SECRET_CONTRACT = Contract(
    name="_looks_like_secret",
    requires=None,
    ensures=_ensures_looks_like_secret,
    cases=tuple((t,) for t, _e in _CASES),
)


def test_the_secret_heuristic_contract_holds():
    n = LOOKS_LIKE_SECRET_CONTRACT.check(_looks_like_secret)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_the_expected_side_of_every_case_is_satisfied():
    for token, expected in _CASES:
        assert _looks_like_secret(token) is expected, f"{token!r}"


def test_a_url_or_path_is_never_a_credential():
    """The False direction. Every one of these would otherwise be redacted out of the log."""
    for token in (
        "https://api.example.com/v1/companies/AAPL/filings?limit=50&offset=0",
        "/Users/someone/Documents/projects/whatisyourname-main/data",
        "./cache/filings/2024/01/very-long-filename-here.json",
        "--output-dir=/tmp/some/fairly/long/directory/path",
    ):
        assert _looks_like_secret(token) is False, token


def test_a_credential_shaped_token_is_redacted():
    """The True direction -- the reason the heuristic exists at all."""
    for token in (
        _LONG_MIXED,
        "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz012345",
        "ghp_0123456789abcdefghijklmnopqrstuvwx",
    ):
        assert _looks_like_secret(token) is True, token


def test_the_contract_refuses_a_body_that_redacts_nothing():
    """Break the body: credentials would be written to the provenance log in clear."""

    def never_a_secret(token: str) -> bool:
        return False

    try:
        LOOKS_LIKE_SECRET_CONTRACT.check(never_a_secret)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a body that redacts nothing")


def test_the_contract_refuses_a_body_that_redacts_everything():
    """The other direction: an over-eager body deletes the tool names from the record."""

    def always_a_secret(token: str) -> bool:
        return True

    try:
        LOOKS_LIKE_SECRET_CONTRACT.check(always_a_secret)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a body that redacts everything")


def test_the_rust_and_python_paths_agree():
    """The port is primary when installed; the clause must hold for whichever ran."""
    from operator1.rust_extension import rust_extension

    rust = rust_extension()
    if rust is None:
        return
    for token, expected in _CASES:
        assert rust.looks_like_secret(token) is expected, f"rust differs on {token!r}"


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_looks_like_secret, LOOKS_LIKE_SECRET_CONTRACT)
    assert wrapped(_LONG_MIXED) is True
    assert wrapped("short") is False
    assert getattr(wrapped, "__wrapped__", None) is _looks_like_secret
