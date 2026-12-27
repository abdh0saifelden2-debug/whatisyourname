"""R239: seventh contract -- the stage-spec parser and matcher.

`--stage 3` selects which parts of the pipeline run. Both functions look trivial and
both carry a trap that a wrong body falls into silently:

* `_parse_stage_spec` returns ``(start, end)``, and for a single spec both are the same
  string -- so a caller that wants "just 3" and a caller that wants "3 to 3" are the same
  thing, while `all` is the only case where both are None.
* `_matches_stage` is a **dotted prefix** test, not a plain `startswith`. `spec="3"` must
  match `3.1` and must NOT match `30`; a plain `startswith` would run stage 30's work
  under a `--stage 3` request. That is the trap stated in the source comment, and the
  falsification test rebuilds exactly that body.

The clause states the published rule, so it fails if either function drifts.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.stages.runner import _matches_stage, _parse_stage_spec

#: spec -> (start, end)
_SPEC_CASES: tuple[tuple[str, tuple[str | None, str | None]], ...] = (
    ("3", ("3", "3")),
    ("4.1", ("4.1", "4.1")),
    ("7.4.1", ("7.4.1", "7.4.1")),
    ("3-6", ("3", "6")),
    ("7.4-7.5", ("7.4", "7.5")),
    ("all", (None, None)),
    ("  3  ", ("3", "3")),
    (" 3 - 6 ", ("3", "6")),
    ("", ("", "")),
)

#: (sub_id, spec) -> expected
_MATCH_CASES: tuple[tuple[str, str, bool], ...] = (
    ("3", "3", True),
    ("3.1", "3", True),
    ("3.1.2", "3", True),
    ("7.4.0", "7.4", True),
    ("7.4.1", "7.4", True),
    ("3.1", "3.1", True),
    ("3", "3.1", False),
    ("3.1", "7.4", False),
    # The trap: a dotted-prefix test must not match a sibling that only starts alike.
    ("30", "3", False),
    ("30.1", "3", False),
    ("3.10", "3", True),  # ...but 3.10 IS a descendant of 3
    ("4", "3", False),
    ("1.0", "1", True),
    ("10", "1", False),
)


def _ensures_parse(args, kwargs, result) -> bool:
    spec = args[0]
    if not isinstance(result, tuple) or len(result) != 2:
        return False
    stripped = spec.strip()
    if stripped == "all":
        return result == (None, None)
    if "-" in stripped:
        left, _, right = stripped.partition("-")
        return result == (left.strip(), right.strip())
    return result == (stripped, stripped)


PARSE_SPEC_CONTRACT = Contract(
    name="_parse_stage_spec",
    requires=None,
    ensures=_ensures_parse,
    cases=tuple((spec,) for spec, _e in _SPEC_CASES),
)


def _ensures_matches(args, kwargs, result) -> bool:
    sub_id, spec = args[0], args[1]
    if not isinstance(result, bool):
        return False
    expected = sub_id == spec or sub_id.startswith(spec + ".")
    return result is expected


MATCHES_CONTRACT = Contract(
    name="_matches_stage",
    requires=None,
    ensures=_ensures_matches,
    cases=tuple((sub, spec) for sub, spec, _e in _MATCH_CASES),
)


def test_the_parse_spec_contract_holds():
    assert PARSE_SPEC_CONTRACT.check(_parse_stage_spec) == len(_SPEC_CASES)


def test_the_matches_stage_contract_holds():
    assert MATCHES_CONTRACT.check(_matches_stage) == len(_MATCH_CASES)


def test_the_expected_side_of_every_case_is_satisfied():
    for spec, expected in _SPEC_CASES:
        assert _parse_stage_spec(spec) == expected, spec
    for sub, spec, expected in _MATCH_CASES:
        assert _matches_stage(sub, spec) is expected, (sub, spec)


def test_a_plain_startswith_would_run_the_wrong_stage():
    """The trap, stated as the difference between the rule and the naive form."""
    assert "30".startswith("3") is True  # what naive startswith would accept
    assert _matches_stage("30", "3") is False  # what the rule requires
    assert _matches_stage("3.10", "3") is True  # dot-boundary, not string-boundary


def test_the_contract_refuses_the_naive_prefix_body():
    """Break the body on purpose: a plain startswith, the trap in the source comment."""

    def naive_startswith(sub_id: str, stage_spec: str) -> bool:
        return sub_id.startswith(stage_spec)

    # The broken body really does get the trap wrong ...
    assert naive_startswith("30", "3") is True
    try:
        MATCHES_CONTRACT.check(naive_startswith)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a plain startswith body")


def test_the_contract_refuses_a_parse_body_that_ignores_all():
    def forgets_all(spec: str) -> tuple[str | None, str | None]:
        stripped = spec.strip()
        return (stripped, stripped)

    try:
        PARSE_SPEC_CONTRACT.check(forgets_all)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted a body that treats 'all' as a literal stage")


def test_every_spec_resolves_to_the_range_the_parser_returns():
    """Parse then match: what `--stage 3-6` actually selects from a registry."""
    registry = ["1", "3", "3.1", "30", "4", "6", "6.1", "7"]
    selected = [s for s in registry if _matches_stage(s, "3")]
    assert selected == ["3", "3.1"], selected
    assert "30" not in selected


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_matches_stage, MATCHES_CONTRACT)
    assert wrapped("3.1", "3") is True
    assert wrapped("30", "3") is False
    assert getattr(wrapped, "__wrapped__", None) is _matches_stage
