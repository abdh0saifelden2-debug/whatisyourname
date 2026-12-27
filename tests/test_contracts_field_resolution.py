"""R256: twenty-second contract -- `types.resolve_field_name`, the registry lookup.

The function is the single place a raw column name becomes a canonical field name:

    "Resolve a raw field name to its canonical equivalent using the registry.
     Returns the canonical name if found, or empty string if not matched."

Measured, it has one gap: **it does not strip whitespace**. `resolve_field_name(
" revenue ")` returns `""`, while `"Revenue"` and `"REVENUE"` both resolve to
`"revenue"` (the case-insensitive branch normalises spaces to underscores but never
trims the ends).

That matters because the one caller is `quality/data_reconciliation.py`, which
normalises DataFrame COLUMN names -- and a column name can arrive padded from a CSV
header or a vendor JSON key. Measured end to end:

    normalize_field_names(pd.DataFrame({" revenue ": [1]})) -> columns [' revenue ']

the column is never renamed, and a frame with both `" revenue "` and `"revenue"` ends
up with two columns that mean the same field (the docstring says duplicate canonical
names are resolved by keeping the first non-null).

The clause states the rule with the trim, and the falsification restores the
no-trim body.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.types import get_alias_map, resolve_field_name

_ALIASES = get_alias_map()


def _first_alias() -> tuple[str, str]:
    """One (alias, canonical) pair from the live registry, for a real-name case."""
    for alias, canonical in _ALIASES.items():
        if alias != canonical:
            return alias, canonical
    return next(iter(_ALIASES.items()))


_ALIAS, _CANONICAL = _first_alias()

#: (raw, expected). The expected side IS the rule.
_CASES: tuple[tuple[str, str], ...] = (
    ("revenue", "revenue"),
    ("Revenue", "revenue"),
    ("REVENUE", "revenue"),
    ("revenue ", "revenue"),
    (" revenue", "revenue"),
    (" revenue ", "revenue"),
    ("Total Revenue", "revenue"),
    ("total_revenue", "revenue"),
    ("nonsense_xyz", ""),
    ("", ""),
    ("   ", ""),
    (_ALIAS, _CANONICAL),
    (_ALIAS.upper(), _CANONICAL),
    (f"  {_ALIAS}  ", _CANONICAL),
)


def _ensures_resolve(args, _kwargs, result) -> bool:
    raw = args[0]
    if not isinstance(result, str):
        return False
    # A result is either "" (no match) or a canonical name the registry knows.
    if result == "":
        # ...and "" may only be returned for a name that genuinely does not resolve,
        # even after trimming.
        stripped = (raw or "").strip()
        if not stripped:
            return True
        # If the trimmed name IS in the alias map (exact or case-insensitive), the
        # function owed a canonical name and returned nothing: a miss.
        for alias in _ALIASES:
            if alias.lower().replace(" ", "_") == stripped.lower().replace(" ", "_"):
                return False
        return True
    return result in set(_ALIASES.values())


RESOLVE_CONTRACT = Contract(
    name="resolve_field_name",
    requires=None,
    ensures=_ensures_resolve,
    cases=tuple((raw,) for raw, _e in _CASES),
)


def test_the_resolve_contract_holds():
    n = RESOLVE_CONTRACT.check(resolve_field_name)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_the_expected_side_of_every_case_is_satisfied():
    for raw, expected in _CASES:
        assert resolve_field_name(raw) == expected, f"{raw!r}"


def test_a_padded_name_resolves_the_same_as_the_bare_one():
    """The gap: a column name from a CSV header can carry padding."""
    for bare in ("revenue", "Total Revenue", _ALIAS):
        canonical = resolve_field_name(bare)
        assert canonical, bare
        for padded in (f" {bare}", f"{bare} ", f"  {bare}  ", f"\t{bare}\n"):
            assert resolve_field_name(padded) == canonical, repr(padded)


def test_case_insensitivity_still_works():
    for raw in ("Revenue", "REVENUE", "reVenue", "TOTAL REVENUE"):
        assert resolve_field_name(raw) == "revenue", raw


def test_an_unknown_name_is_empty_string_not_an_error():
    for raw in ("", "   ", "nonsense_xyz", "no such field at all"):
        assert resolve_field_name(raw) == "", repr(raw)


def test_a_resolved_name_is_always_a_canonical_name_the_registry_knows():
    known = set(_ALIASES.values())
    for raw in (
        "revenue",
        "Total Revenue",
        "Cost of Revenue",
        "Ingresos de actividades ordinarias",
    ):
        got = resolve_field_name(raw)
        if got:
            assert got in known, (raw, got)


def test_the_contract_refuses_the_no_trim_body():
    """Break the body on purpose: the measured original, which never stripped."""

    def no_trim_body(raw_name: str) -> str:
        alias_map = get_alias_map()
        if raw_name in alias_map:
            return alias_map[raw_name]
        raw_lower = raw_name.lower().replace(" ", "_")
        for alias, canonical in alias_map.items():
            if alias.lower().replace(" ", "_") == raw_lower:
                return canonical
        return ""

    assert no_trim_body(" revenue ") == "", "the broken body must reproduce the miss"
    try:
        RESOLVE_CONTRACT.check(no_trim_body)
    except ContractViolation:
        # INTENTIONAL: the falsification loop requires the clause to REFUSE the
        # broken body; a caught ContractViolation is the pass condition.
        return
    raise AssertionError("the clause accepted the body that does not trim")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(resolve_field_name, RESOLVE_CONTRACT)
    assert wrapped("Revenue") == "revenue"
    assert getattr(wrapped, "__wrapped__", None) is resolve_field_name
