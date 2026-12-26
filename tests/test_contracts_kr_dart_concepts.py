"""R381: hundred-and-forty-sixth contract -- `kr_dart_wrapper._map_dart_concept`, the
exact-then-normalised DART Korean account mapping.

The docstring states the rule: "Map DART Korean account name to canonical name. Tries
exact match first, then normalized match (strip whitespace and parenthetical content) to
handle Korean label variations." The body states the variations at its site: "Handles
variations like \"유동자산\" vs \"유 동 자 산\" or \"자본총계(지배)\"".

Measured and pinned:

* **the exact lookup wins**: `_DART_MAP` (85 keys) and `_IFRS_MAP` (34) are merged and
  `매출액` -> **revenue** directly;
* **an unknown Korean account returns `None`** (no fabricated label);
* **the normalised match strips whitespace**: `"매 출 액"` (spaced) -> **revenue**;
* **and strips parenthetical content**: `"매출액(지배)"` -> **revenue**;
* the merge order is `{**_DART_MAP, **_IFRS_MAP}` (IFRS keys shadow DART keys on overlap).

**RECORDED (not a defect, pinned so it cannot drift silently):** the `statement_type`
parameter is **never read** in the body -- measured `_map_dart_concept("매출액", "IS" /
"BS" / "CF" / "")` all return **the same `revenue`**, and an AST scan confirms
`statement_type` does not appear as a load anywhere in the function. The mapping is a
single flat table, so the caller's statement type cannot change the answer. Recorded
because a reader may assume the argument selects a per-statement map.

**The discriminating case is the normalised fallback.** A body doing only the exact lookup
still returns `revenue` for the canonical spelling and would return **`None`** for
`"매 출 액"` and `"매출액(지배)"` -- the two label variations the docstring names
explicitly. The clause pins them.

NOT pinned here: the DART HTTP fetchers (`_fetch_via_dart_fss`, `_fetch_all_financials_bulk`,
`_resolve_corp_code`) and `_dart_throttle`.
"""

from __future__ import annotations

import re

from operator1.clients.canonical_translator import _DART_MAP, _IFRS_MAP
from operator1.clients.kr_dart_wrapper import KRDartClient
from operator1.contracts import Contract, ContractViolation

_COMBINED = {**_DART_MAP, **_IFRS_MAP}
# a known canonical pair for the fixtures: 매출액 -> revenue (present in _DART_MAP)
_KEY = "매출액"
_VALUE = _COMBINED[_KEY]


def _ensures_map(args, _kwargs, result) -> bool:
    concept = args[0]
    if result is not None and not isinstance(result, str):
        return False
    # THE RULE: exact lookup first
    if concept in _COMBINED:
        return result == _COMBINED[concept]
    # THE RULE: normalised match -- strip whitespace and parenthetical content
    normalized = re.sub(r"\s+", "", concept)
    normalized = re.sub(r"\(.*?\)", "", normalized)
    for key, canonical in _COMBINED.items():
        key_norm = re.sub(r"\s+", "", key)
        key_norm = re.sub(r"\(.*?\)", "", key_norm)
        if normalized == key_norm:
            return result == canonical
    return result is None


_CLIENT = KRDartClient.__new__(KRDartClient)
_CASES = (
    (_KEY, "IS"),
    (_KEY + "(지배)", "IS"),
    (" ".join(_KEY), "IS"),
    ("존재하지않는계정", "IS"),
    (_KEY, "BS"),
    (_KEY, ""),
    ("", "IS"),
)

MAP_CONTRACT = Contract(
    name="_map_dart_concept",
    requires=None,
    ensures=_ensures_map,
    cases=tuple((concept, stmt) for concept, stmt in _CASES),
)


def test_the_dart_map_contract_holds():
    # bound method: the framework calls fn(*args) with no `self`
    assert MAP_CONTRACT.check(_CLIENT._map_dart_concept) == len(_CASES)


def test_the_exact_lookup_returns_the_canonical_name():
    assert _CLIENT._map_dart_concept(_KEY, "IS") == _VALUE == "revenue"
    assert len(_DART_MAP) == 85 and len(_IFRS_MAP) == 34


def test_the_normalised_fallback_strips_whitespace_and_parentheticals():
    """The discriminating rule: the two label variations the docstring names."""
    assert _CLIENT._map_dart_concept(" ".join(_KEY), "IS") == _VALUE
    assert _CLIENT._map_dart_concept(_KEY + "(지배)", "IS") == _VALUE


def test_an_unknown_account_is_none():
    assert _CLIENT._map_dart_concept("존재하지않는계정", "IS") is None
    assert _CLIENT._map_dart_concept("", "IS") is None


def test_the_statement_type_is_never_read_recorded_not_a_defect():
    """RECORDED: the argument is accepted and unused, and the answer cannot depend on it."""
    assert _CLIENT._map_dart_concept(_KEY, "IS") == _CLIENT._map_dart_concept(_KEY, "BS")
    assert _CLIENT._map_dart_concept(_KEY, "CF") == _CLIENT._map_dart_concept(_KEY, "")
    import ast
    import pathlib

    tree = ast.parse(pathlib.Path("operator1/clients/kr_dart_wrapper.py").read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "KRDartClient")
    fn = next(
        m for m in cls.body if isinstance(m, ast.FunctionDef) and m.name == "_map_dart_concept"
    )
    loaded = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    assert "statement_type" not in loaded, "statement_type is now read -- update the ledger row"


def test_the_contract_refuses_a_body_without_the_normalised_fallback():
    def exact_only(concept: str, statement_type: str) -> str | None:
        """The pre-contract shortcut: only the exact lookup."""
        return _COMBINED.get(concept)

    spaced = " ".join(_KEY)
    assert exact_only(spaced, "IS") is None
    try:
        MAP_CONTRACT.check(exact_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the exact-only body.
        pass
    else:
        raise AssertionError("the clause accepted a body without the normalised fallback")
    assert not _ensures_map((spaced, "IS"), {}, exact_only(spaced, "IS")), (
        "the clause accepted None for a spaced Korean account name"
    )
