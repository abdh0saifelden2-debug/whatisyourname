"""R446: two-hundred-and-thirty-eighth contract -- `analysis.economic_planes.
get_relationship_plane`, the relationship-type -> economic-plane lookup.

The body loads the cached `economic_planes` config via `_load_planes_config()`
and returns `config.get("relationship_to_plane", {}).get(relationship_type,
"same_plane")`. The config mapping is:

    competitors -> same_plane
    suppliers -> supply
    customers -> consumption
    financial_institutions -> financial_services
    logistics -> logistics
    regulators -> financial_services

Measured and pinned:

* the six configured relationship types return the mapped plane exactly (note
  **regulators -> financial_services** and **competitors -> same_plane**);
* an unknown type -> **same_plane** (the default);
* the empty string -> same_plane;
* the lookup is **exact and case-sensitive**: "SUPPLIERS" falls back to
  same_plane (no lowercasing) -- a discriminating probe because "suppliers" maps
  to "supply".

**Discriminating cases:** each mapping row (the config values), the unknown
default, the empty string, and the case sensitivity.

NOT pinned here: `classify_economic_plane` and the rest of the module.
"""

from __future__ import annotations

from operator1.analysis.economic_planes import _load_planes_config, get_relationship_plane
from operator1.contracts import Contract, ContractViolation


def _expected(relationship_type: str) -> str:
    config = _load_planes_config()
    mapping = config.get("relationship_to_plane", {})
    return mapping.get(relationship_type, "same_plane")


_CASES = (
    ("competitors",),
    ("suppliers",),
    ("customers",),
    ("financial_institutions",),
    ("logistics",),
    ("regulators",),
    ("unknown_type",),
    ("",),
    ("SUPPLIERS",),
)

PLANE_CONTRACT = Contract(
    name="get_relationship_plane",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_relationship_plane_contract_holds():
    assert PLANE_CONTRACT.check(get_relationship_plane) == len(_CASES)


def test_the_six_mappings_reproduce():
    assert get_relationship_plane("competitors") == "same_plane"
    assert get_relationship_plane("suppliers") == "supply"
    assert get_relationship_plane("customers") == "consumption"
    assert get_relationship_plane("financial_institutions") == "financial_services"
    assert get_relationship_plane("logistics") == "logistics"
    assert get_relationship_plane("regulators") == "financial_services"


def test_the_default_and_case_sensitivity():
    assert get_relationship_plane("unknown_type") == "same_plane"
    assert get_relationship_plane("") == "same_plane"
    assert get_relationship_plane("SUPPLIERS") == "same_plane"


def test_the_contract_refuses_the_wrong_default_mutation():
    def wrong_default(relationship_type: str) -> str:
        """Bad: the default is 'unknown_plane' instead of 'same_plane'."""
        config = _load_planes_config()
        return config.get("relationship_to_plane", {}).get(relationship_type, "unknown_plane")

    assert wrong_default("unknown_type") != get_relationship_plane("unknown_type")
    try:
        PLANE_CONTRACT.check(wrong_default)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong default plane.
        pass
    else:
        raise AssertionError("the clause accepted a wrong default plane")


def test_the_contract_refuses_the_lowercased_mutation():
    def lowercased(relationship_type: str) -> str:
        """Bad: lowercases the input so any casing matches the mapping."""
        config = _load_planes_config()
        mapping = config.get("relationship_to_plane", {})
        return mapping.get(relationship_type.lower(), "same_plane")

    assert lowercased("SUPPLIERS") != get_relationship_plane("SUPPLIERS")
    try:
        PLANE_CONTRACT.check(lowercased)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a case-insensitive lookup.
        pass
    else:
        raise AssertionError("the clause accepted a case-insensitive lookup")
