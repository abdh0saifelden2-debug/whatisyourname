"""R267: thirty-third contract -- `types.get_field_info` and `get_alias_map`.

The other half of the field registry (R256 contracted `resolve_field_name`). Two rules:

1. **`get_field_info(canonical)` returns `{}` for an unknown field** -- the docstring says
   so, and the function's guard `info if isinstance(info, dict) else {}` exists for a
   registry entry that is present but malformed.
2. **`get_alias_map()` is closed under itself**: every value is a canonical name AND is
   also a key. That is what makes `resolve_field_name(resolve_field_name(x))` stable --
   resolving a resolved name must give the same name, or a second pass would change it.

Measured on the live registry: 463 aliases, all values are keys, the canonical `revenue`
maps to itself. The clause pins both rules plus idempotence.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.types import get_alias_map, get_field_info

_ALIASES = get_alias_map()


def _ensures_field_info(args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    name = args[0]
    if name not in _ALIASES:
        # an unknown field is an empty dict, never an exception
        return result == {}
    # a known canonical has at least a statement_type and the alias list
    return "statement_type" in result and isinstance(result.get("aliases", []), list)


FIELD_INFO_CONTRACT = Contract(
    name="get_field_info",
    requires=None,
    ensures=_ensures_field_info,
    cases=(
        ("revenue",),
        ("nope_xyz",),
        ("",),
    ),
)


def test_the_field_info_contract_holds():
    assert FIELD_INFO_CONTRACT.check(get_field_info) == len(FIELD_INFO_CONTRACT.cases)


def test_a_known_field_has_a_statement_type_and_aliases():
    info = get_field_info("revenue")
    assert info["statement_type"] == "income"
    assert isinstance(info["aliases"], list) and info["aliases"]


def test_an_unknown_field_is_an_empty_dict_not_an_error():
    for name in ("nope_xyz", "", "revenue_not_a_field"):
        assert get_field_info(name) == {}, name


def test_the_alias_map_is_closed_under_itself():
    """Every value is a canonical name that is ALSO a key: resolving twice is stable."""
    values = set(_ALIASES.values())
    missing = sorted(v for v in values if v not in _ALIASES)
    assert missing == [], f"canonical names missing from the map: {missing[:5]}"


def test_a_canonical_name_maps_to_itself():
    for canonical in set(_ALIASES.values()):
        assert _ALIASES[canonical] == canonical, canonical


def test_resolution_is_idempotent():
    """resolve(resolve(x)) == resolve(x): a second pass must not change the name."""
    from operator1.types import resolve_field_name

    for raw in ("revenue", "totalRevenue", "Total Revenue", "営業収入"):
        once = resolve_field_name(raw)
        assert once, raw
        assert resolve_field_name(once) == once, raw


def test_the_contract_refuses_two_broken_bodies():
    def raises_on_unknown(name):
        """An unknown field raising is the defect the empty-dict rule avoids."""
        if name not in _ALIASES:
            raise KeyError(name)
        return get_field_info(name)

    def returns_none_for_unknown(name):
        """`None` would fail `isinstance(info, dict)` at the caller."""
        return get_field_info(name) if name in _ALIASES else None

    for broken in (raises_on_unknown, returns_none_for_unknown):
        try:
            FIELD_INFO_CONTRACT.check(broken)
        except (ContractViolation, KeyError):
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught violation (or the KeyError the body raises) is the
            # pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_field_info, FIELD_INFO_CONTRACT)
    assert wrapped("revenue")["statement_type"] == "income"
    assert wrapped("nope_xyz") == {}
    assert getattr(wrapped, "__wrapped__", None) is get_field_info
