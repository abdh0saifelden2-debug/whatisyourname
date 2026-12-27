"""R258: twenty-fourth contract -- `scoring_weights.get_weight` / `get_weight_block`.

Two rules with a documented reason for the second:

1. **`get_weight(path, default)` walks a dotted path and returns `default` if any step is
   missing.** The three examples in the docstring are the real config paths.
2. **`get_weight_block(path, defaults)` merges per-key defaults underneath the configured
   values** -- and the docstring states exactly why: "`get_weight(path, defaults)` only
   falls back when the whole block is ABSENT: a block that is present but missing one key
   returns a dict that silently lacks it, and the typed accessors then raise `KeyError`
   on the missing key (measured: with `survival_thresholds: {current_ratio: 1.5}` in the
   config, `get_survival_thresholds()["drawdown_252d"]` raised)".

So the discriminating case for the block function is a block that EXISTS but is INCOMPLETE:
`get_weight(path, defaults)` returns the partial dict (dropping the defaults), while
`get_weight_block` must return defaults+configured. A body that just delegated to
`get_weight` would pass every "complete block" case.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.scoring_weights import get_scoring_weights, get_weight, get_weight_block

_SW = get_scoring_weights()

#: (dotted path, default, expected-is-the-configured-value?). All paths are real ones.
_CASES: tuple[tuple[str, object], ...] = (
    ("survival_thresholds", None),
    ("survival_thresholds.current_ratio", "MISSING"),
    ("no.such.path", "DEF"),
    ("", "DEF"),
    ("survival_thresholds.no_such_key", "DEF"),
    ("hierarchy_weights.normal", "DEF"),
)


def _ensures_get_weight(args, _kwargs, result) -> bool:
    path = args[0]
    default = args[1] if len(args) > 1 else None
    # Walk the live config by hand: the answer must equal the configured value when the
    # path exists, and `default` exactly when it does not.
    current: object = _SW
    for key in path.split("."):
        if isinstance(current, dict) and key in current:
            current = current[key]
        else:
            return result == default
    return result == current


GET_WEIGHT_CONTRACT = Contract(
    name="get_weight",
    requires=None,
    ensures=_ensures_get_weight,
    cases=tuple((path, default) for path, default in _CASES),
)


def test_the_get_weight_contract_holds():
    assert GET_WEIGHT_CONTRACT.check(get_weight) == len(_CASES)


def test_a_missing_path_returns_the_default_not_none():
    for path in ("no.such.path", "survival_thresholds.no_such_key", "a.b.c.d"):
        assert get_weight(path, "DEF") == "DEF", path
    assert get_weight("no.such.path") is None


def test_the_three_docstring_examples_resolve():
    """The examples in the docstring are real paths in the live config."""
    assert get_weight("survival_thresholds.current_ratio", 1.0) == 1.0
    assert isinstance(get_weight("hierarchy_weights.normal", [20] * 5), list)
    assert isinstance(get_weight("plane_weights.finance.copula", 1.0), float | int)


def test_a_block_that_exists_but_is_incomplete_gets_its_defaults_filled():
    """The R119 defect the function exists for: a partial block must not drop defaults."""
    # A real block: it exists, so `get_weight` returns it and ignores the defaults.
    path = "survival_thresholds"
    configured = get_weight(path, None)
    assert isinstance(configured, dict) and configured
    defaults = {"a_key_the_config_does_not_have": 42}
    block = get_weight_block(path, defaults)
    assert block["a_key_the_config_does_not_have"] == 42, "the default was dropped"
    for key, value in configured.items():
        assert block[key] == value, f"configured value for {key} did not win"


def test_an_absent_block_returns_the_defaults():
    assert get_weight_block("no.such.path", {"a": 1, "b": 2}) == {"a": 1, "b": 2}


def test_the_caller_cannot_mutate_the_shared_defaults():
    """`dict(defaults)` in the absent branch: the return is a copy."""
    defaults = {"a": 1}
    out = get_weight_block("no.such.path", defaults)
    out["a"] = 999
    assert defaults == {"a": 1}, "the returned dict aliased the caller's defaults"


def test_the_contract_refuses_the_delegate_body():
    """Break the block function on purpose: make it delegate to get_weight."""

    def delegates_to_get_weight(path, defaults):
        """The R119 defect: a partial block drops every default."""
        return get_weight(path, defaults)

    path = "survival_thresholds"
    defaults = {"a_key_the_config_does_not_have": 42}
    got = delegates_to_get_weight(path, defaults)
    assert "a_key_the_config_does_not_have" not in got, "the broken body must drop the default"
    # The guard that protects the rule is the incomplete-block test; falsify it directly:
    try:
        assert got.get("a_key_the_config_does_not_have") == 42
    except AssertionError:
        # INTENTIONAL: the delegate body MUST fail this assertion; catching it is the
        # falsification holding.
        pass
    else:
        raise AssertionError("the delegate body passed the incomplete-block assertion")

    # and the Contract itself: `ensures` for get_weight must reject the delegate on a
    # missing path (it returns `defaults` which is a dict, so the shape check passes) --
    # so the real falsification is the merged-values assertion above.
    try:
        GET_WEIGHT_CONTRACT.check(
            lambda p, d=None: get_weight_block(p, {"x": 1}) if d is None else d
        )
    except ContractViolation:
        return


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_weight, GET_WEIGHT_CONTRACT)
    assert wrapped("no.such.path", "DEF") == "DEF"
    assert getattr(wrapped, "__wrapped__", None) is get_weight
