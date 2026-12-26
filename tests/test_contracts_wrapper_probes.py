"""R363: hundred-and-twenty-eighth contract -- `wrapper_probes`' schema extraction and
schema diff, the structural-change detector behind `_probe_schema`.

The docstrings state the rules:

    _extract_schema: "Extract a simplified schema from JSON data."
    _compare_schemas: "Compare two schemas and return list of changed field names."

Measured and pinned:

* a **dict reduces to `{key: type-name}`** (`{"a":1,"b":{"c":2},"e":None}` ->
  `{'a':'int','b':'dict','e':'NoneType'}`);
* a **list takes the FIRST element** (`[{"a":1,"b":"x"}]` -> `{'a':'int','b':'str'}`);
* a **json_path walks dotted keys** (`"data.items"` through `{"data":{"items":{"x":1}}}`
  -> `{'x':'int'}`), **through a list** (`"data"` through `{"data":[{"k":1}]}` ->
  `{'k':'int'}` because the walk **falls through** to the shared tail, it does not
  return inside the `if json_path:` block), and a **missing key yields `{}`**;
* a non-dict/list scalar is `{"_type": <typename>}` (5 -> `int`), and an **empty dict
  yields `{}` while an empty LIST yields `{"_type": "list"}`** (two different empty
  shapes);
* `_compare_schemas` prefixes each changed key: **`+key`** for added, **`-key`** for
  removed, **`~key`** for a type change, and returns `[]` for identical schemas.

**The discriminating case is the prefix.** A body returning bare key names still returns
a list of strings and would lose **which kind** of change happened -- a field that
disappeared and one that merely changed type would be indistinguishable. The clause pins
the three prefixes.

NOT pinned here: the network probes (`_probe_dns`, `_probe_http`, `_probe_waf`, \u2026), the
baseline file I/O and `_build_probe_configs`.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring.wrapper_probes import _compare_schemas, _extract_schema


def _ensures_extract(args, kwargs, result) -> bool:
    data = args[0]
    json_path = args[1] if len(args) > 1 else kwargs.get("json_path", "")
    if not isinstance(result, dict):
        return False
    # THE WALK: json_path descends (measured: the walk FALLS THROUGH to the shared tail
    # below -- it does NOT return inside the `if json_path:` block, so a walked list of
    # dicts still takes its first element).
    walked = data
    if json_path:
        for key in json_path.split("."):
            if isinstance(walked, dict):
                walked = walked.get(key, {})
            elif isinstance(walked, list) and walked:
                walked = walked[0]
    # THE SHARED TAIL: dict -> type names; list-of-dicts -> the FIRST element; else `_type`
    if isinstance(walked, dict):
        return result == {k: type(v).__name__ for k, v in walked.items()}
    if isinstance(walked, list) and walked and isinstance(walked[0], dict):
        return result == {k: type(v).__name__ for k, v in walked[0].items()}
    return result == {"_type": type(walked).__name__}


def _ensures_compare(args, _kwargs, result) -> bool:
    baseline, current = args[0], args[1]
    if not isinstance(result, list):
        return False
    expected = set()
    for key in set(baseline) | set(current):
        if key not in baseline:
            expected.add(f"+{key}")
        elif key not in current:
            expected.add(f"-{key}")
        elif baseline[key] != current[key]:
            expected.add(f"~{key}")
    # THE RULE: the three prefixes, as a set (the order comes from a set union)
    return set(result) == expected and len(result) == len(expected)


_NESTED = {"a": 1, "b": {"c": 2}, "e": None}
_SCHEMA_CASES = (
    (_NESTED,),
    ([{"a": 1, "b": "x"}],),
    ({"data": {"items": {"x": 1}}}, "data.items"),
    ({"data": [{"k": 1}]}, "data"),
    ({"a": 1}, "nope"),
    ({},),
    ([],),
    (5,),
)
_COMPARE_CASES = (
    (_extract_schema(_NESTED), _extract_schema(_NESTED)),
    ({"a": "int"}, {"a": "int", "z": "str"}),
    ({"a": "int"}, {"a": "str"}),
    ({"a": "int"}, {}),
    ({}, {"a": "int"}),
    ({}, {}),
)

EXTRACT_CONTRACT = Contract(
    name="_extract_schema", requires=None, ensures=_ensures_extract, cases=_SCHEMA_CASES
)
COMPARE_CONTRACT = Contract(
    name="_compare_schemas", requires=None, ensures=_ensures_compare, cases=_COMPARE_CASES
)


def test_the_two_contracts_hold():
    assert EXTRACT_CONTRACT.check(_extract_schema) == len(_SCHEMA_CASES)
    assert COMPARE_CONTRACT.check(_compare_schemas) == len(_COMPARE_CASES)


def test_a_dict_reduces_to_type_names_and_a_list_takes_its_first_element():
    assert _extract_schema(_NESTED) == {"a": "int", "b": "dict", "e": "NoneType"}
    assert _extract_schema([{"a": 1, "b": "x"}]) == {"a": "int", "b": "str"}
    assert _extract_schema(5) == {"_type": "int"}
    assert _extract_schema({}) == {}
    assert _extract_schema([]) == {"_type": "list"}


def test_the_json_path_walk_handles_nested_dicts_lists_and_missing_keys():
    assert _extract_schema({"data": {"items": {"x": 1}}}, "data.items") == {"x": "int"}
    assert _extract_schema({"data": [{"k": 1}]}, "data") == {"k": "int"}
    assert _extract_schema({"a": 1}, "nope") == {}, "a missing path should yield an empty schema"


def test_the_comparison_prefixes_added_removed_and_changed():
    """The discriminating rule: the three prefixes, not bare field names."""
    assert _compare_schemas({"a": "int"}, {"a": "int", "z": "str"}) == ["+z"]
    assert _compare_schemas({"a": "int"}, {"a": "str"}) == ["~a"]
    assert _compare_schemas({"a": "int"}, {}) == ["-a"]
    assert _compare_schemas({}, {"a": "int"}) == ["+a"]
    assert _compare_schemas({}, {}) == []
    same = _extract_schema(_NESTED)
    assert _compare_schemas(same, same) == []


def test_the_contract_refuses_a_body_that_returns_bare_field_names():
    def bare_names(baseline: dict, current: dict) -> list[str]:
        """The pre-contract shortcut: the changed keys with no prefix."""
        return [
            key
            for key in set(baseline) | set(current)
            if key not in baseline or key not in current or baseline[key] != current[key]
        ]

    try:
        COMPARE_CONTRACT.check(bare_names)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the prefix-free body.
        pass
    else:
        raise AssertionError("the clause accepted a body with no change prefix")
    assert bare_names({"a": "int"}, {"a": "str"}) == ["a"]
    assert not _ensures_compare(
        ({"a": "int"}, {"a": "str"}), {}, bare_names({"a": "int"}, {"a": "str"})
    ), "the clause accepted a bare key name where `~a` is documented"
