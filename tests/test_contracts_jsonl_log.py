"""R238: sixth contract -- `jsonl_log.json_safe`, the recursive JSON sanitiser.

The rule is a property of a STRUCTURE, not of one value, which is what makes it the
right subject for a clause: "replace non-finite floats with None so the output is real
JSON". The failure it exists for is silent -- `json.dumps` writes bare `NaN`, which
Python and `jq` accept and every strict parser rejects, so a log file can be invalid
for months and nobody notices until a browser or a Go consumer reads it.

So the clause quantifies over the whole value: for any structure, the result must
**round-trip through strict JSON**, contain no non-finite float at any depth, and be
otherwise identical to the input (same keys, same order, same length, same scalars).
That last part is the half a wrong body breaks: a sanitiser that drops keys, or that
replaces every float with None, also produces valid JSON.
"""

from __future__ import annotations

import json
import math

from operator1.contracts import Contract, ContractViolation, checked
from operator1.jsonl_log import json_safe

_NAN = float("nan")
_INF = float("inf")

#: (value,) -- the argument tuples. Nested, mixed, and containing both infinities.
_CASES: tuple[tuple[object, ...], ...] = (
    ({"v": _NAN},),
    ({"v": _INF},),
    ({"v": float("-inf")},),
    ({"v": 0.0},),
    ({"v": 1.5},),
    ([_NAN, 1.0, _INF],),
    ({"outer": {"inner": [_NAN, {"x": _INF}]}},),
    ((_NAN, 2.0),),
    ({"nested": [[[{"deep": _NAN}]]]},),
    ({},),
    ([],),
    ({"a": "text", "b": 3, "c": True, "d": None},),
)


def _has_non_finite(value: object) -> bool:
    """True when a non-finite float appears anywhere inside *value*."""
    if isinstance(value, float):
        return not math.isfinite(value)
    if isinstance(value, dict):
        return any(_has_non_finite(v) for v in value.values())
    if isinstance(value, list | tuple):
        return any(_has_non_finite(v) for v in value)
    return False


def _ensures_json_safe(args, kwargs, result) -> bool:
    original = args[0]
    # 1. Nothing non-finite survives, at any depth.
    if _has_non_finite(result):
        return False
    # 2. It is real JSON: strict parsing (allow_nan=False) must accept it.
    try:
        json.dumps(result, allow_nan=False)
    except (TypeError, ValueError):
        return False
    # 3. And it did NOT change anything except the non-finite floats.
    return _shape_preserved(original, result)


def _shape_preserved(original: object, result: object) -> bool:
    """The result must equal the input everywhere the input was finite."""
    if isinstance(original, dict):
        if not isinstance(result, dict) or list(original) != list(result):
            return False
        return all(_shape_preserved(original[k], result[k]) for k in original)
    if isinstance(original, list | tuple):
        if not isinstance(result, list) or len(original) != len(result):
            return False
        return all(_shape_preserved(a, b) for a, b in zip(original, result, strict=True))
    if isinstance(original, float):
        if not math.isfinite(original):
            return result is None  # the one documented change
        return result == original
    return result == original


JSON_SAFE_CONTRACT = Contract(
    name="json_safe",
    requires=None,
    ensures=_ensures_json_safe,
    cases=_CASES,
)


def test_the_json_safe_contract_holds():
    n = JSON_SAFE_CONTRACT.check(json_safe)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_a_python_round_trip_would_accept_the_original_but_strict_json_would_not():
    """The reason the function exists, measured rather than asserted."""
    import pytest

    payload = {"v": _NAN}
    # Python's own json accepts the bare NaN token (the silent-invalidity trap)...
    assert math.isnan(json.loads(json.dumps(payload))["v"])
    # ...while a strict writer refuses to produce it at all.
    with pytest.raises(ValueError):
        json.dumps(payload, allow_nan=False)
    # ...and after the sanitiser, strict JSON accepts it.
    strict = json.dumps(json_safe(payload), allow_nan=False)
    assert json.loads(strict) == {"v": None}


def test_keys_and_order_are_preserved():
    """A sanitiser that dropped keys would also emit valid JSON."""
    got = json_safe({"z": 1, "a": _NAN, "m": {"b": 2}})
    assert list(got) == ["z", "a", "m"]
    assert got["a"] is None and got["m"] == {"b": 2}


def test_a_finite_float_is_not_touched():
    """The over-eager-body failure: replacing every float with None loses data."""
    assert json_safe({"v": 1.25}) == {"v": 1.25}
    assert json_safe(0.0) == 0.0
    assert isinstance(json_safe(1), int) and not isinstance(json_safe(1), bool)


def test_the_contract_refuses_two_broken_bodies():
    def drops_the_recursion(value):
        """Top-level only: nested NaN survives and the file is still invalid."""
        if isinstance(value, float):
            return None if not math.isfinite(value) else value
        return value

    def nukes_every_float(value):
        """Always None: valid JSON, silently loses every number."""
        if isinstance(value, float):
            return None
        if isinstance(value, dict):
            return {k: nukes_every_float(v) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [nukes_every_float(v) for v in value]
        return value

    for broken in (drops_the_recursion, nukes_every_float):
        try:
            JSON_SAFE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_rust_and_python_paths_agree():
    from operator1.rust_extension import rust_extension

    rust = rust_extension()
    if rust is None:
        return
    for (value,) in _CASES:
        assert rust.json_safe(value) == json_safe(value), repr(value)


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(json_safe, JSON_SAFE_CONTRACT)
    assert wrapped({"v": _NAN}) == {"v": None}
    assert getattr(wrapped, "__wrapped__", None) is json_safe
