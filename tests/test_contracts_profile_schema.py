"""R244: eleventh contract -- `profile_schema.validate_profile`, the profile contract.

This is the function that decides whether a company profile is shippable. Its own
docstring is the contract:

    "Returns: List of issue strings. Empty list means the profile is valid."

and R217 made the Rust `validate_profile` the PRIMARY path, with this Python body as the
fallback. R192-R203 were all silent misses of the kind this validator exists to catch, so
the clause states exactly what it must catch:

1. every key in `REQUIRED_PROFILE_KEYS` that is absent or None is one issue, and the
   issue names the key (so a reader can see WHICH producer to look at);
2. every section in `AVAILABLE_FLAG_SECTIONS` that is a dict must carry `available`;
3. a section that reports `available` must carry the fields in
   `AVAILABLE_SECTION_FIELDS` that the report renders from it;
4. a valid profile produces the EMPTY list -- the only acceptable silence.

Point 4 is the discriminating half: a validator that returns issues for everything would
satisfy 1-3 trivially. The falsification test rebuilds both a "reports nothing" and a
"reports everything" body.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.report.profile_schema import (
    AVAILABLE_FLAG_SECTIONS,
    AVAILABLE_SECTION_FIELDS,
    REQUIRED_PROFILE_KEYS,
    validate_profile,
)


def _valid_profile() -> dict:
    """The smallest profile the validator accepts: every required key present and
    non-None, every availability-flagged section carrying its flag, and no section
    claiming `available` without its fields."""
    profile: dict = {k: {} for k in REQUIRED_PROFILE_KEYS}
    for key in AVAILABLE_FLAG_SECTIONS:
        profile[key] = {"available": False}
    return profile


def _profile_missing(key: str) -> dict:
    p = _valid_profile()
    del p[key]
    return p


def _profile_none(key: str) -> dict:
    p = _valid_profile()
    p[key] = None
    return p


def _profile_without_flag(key: str) -> dict:
    p = _valid_profile()
    p[key] = {}
    return p


def _profile_available_without_fields(key: str) -> dict:
    p = _valid_profile()
    p[key] = {"available": True}
    return p


#: One case per contract clause: the PROFILE is the argument, and the expectation is
#: checked against it by the clause below (a Contract case is the call's arguments, so
#: the expectation cannot ride along in the tuple).
_CASES: tuple[tuple[dict, str], ...] = (
    (_valid_profile(), ""),
    *[(_profile_missing(k), "Missing required key") for k in REQUIRED_PROFILE_KEYS],
    *[(_profile_none(k), "is None") for k in REQUIRED_PROFILE_KEYS],
    *[(_profile_without_flag(k), "missing 'available' flag") for k in AVAILABLE_FLAG_SECTIONS],
    *[
        (_profile_available_without_fields(k), "reports available but is missing")
        for k in AVAILABLE_SECTION_FIELDS
    ],
)


def _ensures_validate(args, kwargs, result) -> bool:
    """The rule, restated per profile: every issue returned must be justified, and a
    valid profile must draw none.

    The clause cannot know which key a profile was built to omit unless it recomputes
    it, so it re-derives the expectation from the profile itself, which is what a reader
    of the validator needs anyway: an issue is only legitimate if something in
    REQUIRED_PROFILE_KEYS / AVAILABLE_FLAG_SECTIONS / AVAILABLE_SECTION_FIELDS says so.
    """
    profile = args[0]
    if not isinstance(result, list) or not all(isinstance(i, str) for i in result):
        return False
    # Recompute what SHOULD be reported by the published tables.
    expected: list[str] = []
    for key in REQUIRED_PROFILE_KEYS:
        if key not in profile:
            expected.append(f"Missing required key '{key}'")
        elif profile[key] is None:
            expected.append(f"Key '{key}' is None")
    for key in AVAILABLE_FLAG_SECTIONS:
        section = profile.get(key, {})
        if isinstance(section, dict) and "available" not in section:
            expected.append(f"Section '{key}' is missing 'available' flag")
    for key, fields in AVAILABLE_SECTION_FIELDS.items():
        section = profile.get(key)
        if (
            isinstance(section, dict)
            and section.get("available")
            and any(f not in section for f in fields)
        ):
            expected.append(f"Section '{key}' reports available but is missing")
    # Every returned issue must be one of the expected prefixes, and every expected
    # issue must appear -- so neither "reports nothing" nor "reports everything" passes.
    return all(any(e in issue for issue in result) for e in expected) and all(
        any(e in issue for e in expected) for issue in result
    )


VALIDATE_CONTRACT = Contract(
    name="validate_profile",
    requires=None,
    ensures=_ensures_validate,
    cases=tuple((profile,) for profile, _e in _CASES),
)


def test_the_validate_profile_contract_holds():
    n = VALIDATE_CONTRACT.check(validate_profile)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_a_valid_profile_produces_no_issues():
    """The empty list is the only silence that means "valid"."""
    assert validate_profile(_valid_profile()) == []


def test_every_required_key_is_reported_when_missing_or_none():
    """Both directions of presence: absent and present-but-None are different bugs."""
    for key in REQUIRED_PROFILE_KEYS:
        missing = validate_profile(_profile_missing(key))
        assert any("Missing required key" in i and key in i for i in missing), (key, missing)
        none = validate_profile(_profile_none(key))
        assert any(key in i and "None" in i for i in none), (key, none)


def test_an_available_section_missing_its_fields_is_an_issue():
    """R192-R203's class: the report renders from fields nobody checked were present."""
    for key in AVAILABLE_SECTION_FIELDS:
        issues = validate_profile(_profile_available_without_fields(key))
        assert any(key in i and "missing" in i for i in issues), (key, issues)


def test_an_unavailable_section_needs_no_fields():
    """`available: False` is the honest "no data" state, and must NOT be an issue."""
    p = _valid_profile()
    for key in AVAILABLE_SECTION_FIELDS:
        p[key] = {"available": False}
    assert validate_profile(p) == []


def test_the_rust_and_python_paths_agree():
    """R217 made the Rust validator primary; the two must not drift. Compared on a
    sample of the case table rather than all 130 cases (the Rust call is per-profile)."""
    import pytest

    pytest.importorskip("op1_core")
    import sys

    from operator1.report import profile_schema as ps

    sample = [_valid_profile(), _profile_missing(next(iter(REQUIRED_PROFILE_KEYS)))]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [ps.validate_profile(p) for p in sample]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved
    rs = [ps.validate_profile(p) for p in sample]
    assert py == rs


def test_the_contract_refuses_three_broken_bodies():
    def reports_nothing(profile: dict) -> list[str]:
        """A validator that says every profile is fine -- the R192-R203 failure mode."""
        return []

    def reports_everything(profile: dict) -> list[str]:
        """A validator that flags a valid profile: the report would say "invalid"."""
        return ["something is wrong"]

    def correct_plus_a_spurious_issue(profile: dict) -> list[str]:
        """The discriminating body, and the reason the first falsification passed:

        `reports_everything` was already refused by the missing-key cases (its single
        issue does not name the missing key), so the "extra issue" direction had NO
        case that could fail. This body returns the RIGHT issues plus one invented one,
        which only a clause that checks BOTH directions can catch.
        """
        return [*validate_profile(profile), "Section 'ghost' is missing 'available' flag"]

    for broken in (reports_nothing, reports_everything, correct_plus_a_spurious_issue):
        try:
            VALIDATE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(validate_profile, VALIDATE_CONTRACT)
    # `checked` passes the CALL's args to `ensures`, and this clause re-derives the
    # expectation from the profile, so the wrapper can be exercised on a plain call.
    assert wrapped(_valid_profile()) == []
    assert getattr(wrapped, "__wrapped__", None) is validate_profile
