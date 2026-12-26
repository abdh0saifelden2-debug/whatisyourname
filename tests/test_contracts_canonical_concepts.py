"""R382: hundred-and-forty-seventh contract -- `canonical_translator._map_concept`, the
four-step concept resolution chain, and `get_concept_map`.

The docstring states the chain: "Map a raw concept name to its canonical equivalent. Tries
exact match first, then prefix-stripped match, then alias resolution, then checks if the
concept is already a canonical name."

Measured and pinned:

* **an empty concept is `""`** (the first guard);
* **exact match wins**: the first key of the `us_sec_edgar` map (`us-gaap:Revenues`)
  resolves to **revenue**, with the `_FIELD_ALIASES` applied on the mapped RESULT too;
* **the namespace prefix is stripped and retried**: `"ifrs-full:<key>"` still resolves to
  **revenue** (the `":" in concept` branch, matching a map key that `endswith` the short
  name);
* **case-insensitive match against the map keys** (the `key.lower() == concept_lower`
  branch, documented as handling FRS102/UK-GAAP variations): the mapped VALUE upper-cased
  still resolves to **revenue**;
* **a concept that IS already canonical resolves to itself** (`"revenue"` -> `revenue`,
  via the `CANONICAL_INCOME | CANONICAL_BALANCE | CANONICAL_CASHFLOW` set);
* **an unknown concept is `""`** (the final return), never a fabricated name;
* `get_concept_map` returns a **copy** of the market's dict, and `{}` for an unknown market.

**The discriminating case is the namespace strip.** A body without the `":" in concept`
branch still resolves the plain key and the canonical name and would return **`""`** for
every XBRL concept (`us-gaap:Revenues`), which is the shape the US SEC filings actually
carry. The clause pins it.

NOT pinned here: the LLM fuzzy resolver (`resolve_unmapped_concepts_llm`),
`translate_financials` and the market maps' contents.
"""

from __future__ import annotations

from operator1.clients.canonical_translator import (
    _FIELD_ALIASES,
    _MARKET_CONCEPT_MAPS,
    CANONICAL_BALANCE,
    CANONICAL_CASHFLOW,
    CANONICAL_INCOME,
    _map_concept,
    get_concept_map,
)
from operator1.contracts import Contract, ContractViolation

_MARKET = next(iter(_MARKET_CONCEPT_MAPS))
_MAP = get_concept_map(_MARKET)
_KEY = next(iter(_MAP))
_VALUE = _MAP[_KEY]
_ALL_CANONICAL = CANONICAL_INCOME | CANONICAL_BALANCE | CANONICAL_CASHFLOW


def _ensures_map(args, _kwargs, result) -> bool:
    concept, concept_map = args[0], args[1]
    if not isinstance(result, str):
        return False
    # THE RULE: empty in, empty out
    if not concept:
        return result == ""
    # THE RULE: exact match, then aliases on the RESULT
    if concept in concept_map:
        return result == _FIELD_ALIASES.get(concept_map[concept], concept_map[concept])
    # THE RULE: namespace stripped, then a key that endswith the short name
    if ":" in concept:
        short = concept.split(":")[-1]
        for key, canonical in concept_map.items():
            if key.endswith(short):
                return result == _FIELD_ALIASES.get(canonical, canonical)
    # THE RULE: the alias map on a lower/snake-cased spelling
    concept_lower = concept.lower().replace(" ", "_")
    if concept_lower in _FIELD_ALIASES:
        return result == _FIELD_ALIASES[concept_lower]
    # THE RULE: a case-insensitive key match
    for key, canonical in concept_map.items():
        if key.lower() == concept_lower or key.lower().replace(" ", "_") == concept_lower:
            return result == _FIELD_ALIASES.get(canonical, canonical)
    # THE RULE: already-canonical names resolve to themselves
    if concept_lower in _ALL_CANONICAL:
        return result == concept_lower
    return result == ""


_CASES = (
    (_KEY, _MAP),
    ("", _MAP),
    ("ifrs-full:" + _KEY, _MAP),
    (_VALUE.upper(), _MAP),
    ("revenue", _MAP),
    ("zzz-nope", _MAP),
    (_KEY, {}),
)

MAP_CONTRACT = Contract(name="_map_concept", requires=None, ensures=_ensures_map, cases=_CASES)


def test_the_concept_map_contract_holds():
    assert MAP_CONTRACT.check(_map_concept) == len(_CASES)


def test_the_exact_match_and_the_namespace_strip():
    assert _map_concept(_KEY, _MAP) == "revenue"
    assert _map_concept("ifrs-full:" + _KEY, _MAP) == "revenue"
    assert _KEY.startswith("us-gaap:"), _KEY


def test_an_empty_concept_and_an_unknown_one_are_empty_strings():
    assert _map_concept("", _MAP) == ""
    assert _map_concept("zzz-nope", _MAP) == ""


def test_a_case_variant_and_the_canonical_name_itself_resolve():
    assert _map_concept(_VALUE.upper(), _MAP) == "revenue"
    assert _map_concept("revenue", _MAP) == "revenue"
    assert "revenue" in _ALL_CANONICAL


def test_get_concept_map_returns_a_copy_and_empty_for_an_unknown_market():
    got = get_concept_map(_MARKET)
    assert got == _MAP and got is not _MAP, "a copy is required so callers cannot mutate the table"
    got["mutated"] = "x"
    assert "mutated" not in _MARKET_CONCEPT_MAPS[_MARKET]
    assert get_concept_map("nope") == {}


def test_the_contract_refuses_a_body_without_the_namespace_strip():
    def exact_and_canonical_only(concept: str, concept_map: dict[str, str]) -> str:
        """The pre-contract shortcut: no `':' in concept` branch."""
        if not concept:
            return ""
        if concept in concept_map:
            return concept_map[concept]
        lower = concept.lower().replace(" ", "_")
        if lower in _ALL_CANONICAL:
            return lower
        return ""

    prefixed = "ifrs-full:" + _KEY
    assert exact_and_canonical_only(prefixed, _MAP) == ""
    assert _map_concept(prefixed, _MAP) == "revenue"
    try:
        MAP_CONTRACT.check(exact_and_canonical_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the namespace-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that cannot strip a namespace")
    assert not _ensures_map((prefixed, _MAP), {}, exact_and_canonical_only(prefixed, _MAP)), (
        "the clause accepted an empty mapping for a namespaced XBRL concept"
    )
