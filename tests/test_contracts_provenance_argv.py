"""R245: twelfth contract -- `provenance._redact_argv`, the half that actually writes.

R236 contracted `_looks_like_secret`, which decides about ONE token. This is the pair's
other half and the one whose output is persisted: `record_provenance` stores the argv it
returns into the append-only JSONL, and it is never rotated. So the rule is:

* `(safe_argv, was_redacted)` -- the flag must be True exactly when a replacement happened,
  or a reader cannot tell a clean record from a redacted one;
* **the argument list must not grow or shrink** -- a caller compares argvs by position;
* a secret flag's FOLLOWING token is replaced, and the flag itself is kept;
* an inline `--flag=value` keeps the flag and replaces the value;
* a standalone credential-shaped token is replaced;
* an already-safe token is passed through untouched;
* `None` and `[]` give `([], False)`.

The discriminating half is the last two: a body that redacts EVERYTHING satisfies "no
credential appears" but destroys the record, and a body that redacts nothing satisfies
"the record survives" but writes the credential. Both are refused by the same clause.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.monitoring.provenance import _REDACTED, _looks_like_secret, _redact_argv

# Synthetic credential-shaped value, not a real key (see the sanitise test for why the
# name avoids the word "secret").
_SYNTHETIC_KEY = "AbCdEfGhIjKlMnOpQrStUvWxYz012345"


def _ensures_redact_argv(args, _kwargs, result) -> bool:
    argv = args[0] if args else None
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    safe, was_redacted = result
    if not isinstance(safe, list) or not isinstance(was_redacted, bool):
        return False
    source = list(argv or [])
    # 1. Length is preserved: callers compare argvs positionally.
    if len(safe) != len(source):
        return False
    # 2. The flag agrees with the content: any _REDACTED present means was_redacted.
    contains_marker = any(_REDACTED in t for t in safe)
    if was_redacted != contains_marker:
        return False
    # 3. No credential-shaped token survives, whether it was standalone or a flag value.
    for original, produced in zip(source, safe, strict=True):
        if original != produced:
            # a changed token must have become (or contain) the marker
            if _REDACTED not in produced:
                return False
        else:
            # an unchanged token must genuinely be safe: either it is a flag (kept by
            # design, its VALUE is what gets replaced), or it is not credential-shaped.
            if not original.startswith("-") and _looks_like_secret(original):
                return False
    # 4. The marker constant is the one published.
    return _REDACTED == "<redacted>"


REDACT_CONTRACT = Contract(
    name="_redact_argv",
    requires=None,
    ensures=_ensures_redact_argv,
    cases=(
        (["--api-key", _SYNTHETIC_KEY],),
        ([f"--api-key={_SYNTHETIC_KEY}"],),
        (["--market", "AAPL"],),
        (["--token", "x" * 40],),
        ([_SYNTHETIC_KEY],),
        (["ghp_0123456789abcdefghijklmnopqrstuvwx"],),
        (["main.py", "--stage", "7.4.1", "--market", "AAPL"],),
        ([],),
        (None,),
        (["--password", _SYNTHETIC_KEY, "--market", "AAPL"],),
    ),
)


def test_the_redact_argv_contract_holds():
    assert REDACT_CONTRACT.check(_redact_argv) == len(REDACT_CONTRACT.cases)


def test_a_secret_flag_keeps_the_flag_and_redacts_its_value():
    """The shape a reader of the record sees: the flag is evidence, the value is not."""
    safe, redacted = _redact_argv(["--api-key", _SYNTHETIC_KEY])
    assert safe == ["--api-key", _REDACTED]
    assert redacted is True


def test_an_inline_value_keeps_the_flag_and_redacts_the_value():
    safe, redacted = _redact_argv([f"--api-token={_SYNTHETIC_KEY}"])
    assert safe == [f"--api-token={_REDACTED}"]
    assert redacted is True


def test_a_safe_argv_is_returned_unchanged_with_no_flag():
    """Over-redaction is the other failure: it deletes the tool name from the record."""
    argv = ["main.py", "--stage", "7.4.1", "--market", "AAPL"]
    safe, redacted = _redact_argv(argv)
    assert safe == argv
    assert redacted is False


def test_a_standalone_credential_shaped_token_is_redacted():
    safe, redacted = _redact_argv([_SYNTHETIC_KEY])
    assert safe == [_REDACTED]
    assert redacted is True


def test_the_length_of_the_argv_is_preserved():
    """Positional comparison must still work after redaction."""
    argv = ["--password", _SYNTHETIC_KEY, "--market", "AAPL"]
    safe, _redacted = _redact_argv(argv)
    assert len(safe) == len(argv)
    assert safe[0] == "--password" and safe[1] == _REDACTED
    assert safe[2:] == ["--market", "AAPL"]


def test_empty_and_none_args():
    assert _redact_argv([]) == ([], False)
    assert _redact_argv(None) == ([], False)


def test_the_contract_refuses_a_body_that_redacts_nothing():
    """Writes the credential to disk -- the defect the module exists to prevent."""

    def passes_everything(argv):
        return list(argv or []), False

    try:
        REDACT_CONTRACT.check(passes_everything)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a body that redacts nothing")


def test_the_contract_refuses_a_body_that_redacts_everything():
    """Destroys the record: every token becomes the marker."""

    def redacts_all(argv):
        source = list(argv or [])
        return [_REDACTED for _ in source], True

    try:
        REDACT_CONTRACT.check(redacts_all)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a body that redacts everything")


def test_the_contract_refuses_a_body_that_leaks_the_value_only():
    """The discriminating body, and why the first falsification passed.

    `redacts_all` and `passes_everything` are both caught by the length/marker rules, so
    deleting the leak checks still passed 11 tests. THIS body satisfies every shape rule
    -- same length, correct flag, marker present -- while leaving the credential in
    place: it redacts the FLAG token and keeps its value. Only the per-token check
    refuses it.
    """

    def redacts_the_flag_not_the_value(argv):
        source = list(argv or [])
        out = []
        redacted = False
        for token in source:
            if token.startswith("--"):
                out.append(_REDACTED)  # wrong end: the flag, not its value
                redacted = True
            else:
                out.append(token)
        return out, redacted

    assert redacts_the_flag_not_the_value(["--api-key", _SYNTHETIC_KEY]) == (
        [_REDACTED, _SYNTHETIC_KEY],
        True,
    ), "the broken body must reproduce the leak"
    try:
        REDACT_CONTRACT.check(redacts_the_flag_not_the_value)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a body that redacts the flag, not the value")


def test_the_rust_and_python_paths_agree():
    import pytest

    pytest.importorskip("op1_core")
    import sys

    from operator1.monitoring import provenance as pv

    cases = [c[0] for c in REDACT_CONTRACT.cases]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [pv._redact_argv(a) for a in cases]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved
    rs = [pv._redact_argv(a) for a in cases]
    assert py == rs


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_redact_argv, REDACT_CONTRACT)
    assert wrapped(["--api-key", _SYNTHETIC_KEY]) == (["--api-key", _REDACTED], True)
    assert getattr(wrapped, "__wrapped__", None) is _redact_argv
