"""R248: fifteenth contract -- `secrets_loader.get_key_pool`, the rotation list.

This one is about a LIST a rotation loop consumes: `get_key_pool` says

    "Split a secret value into a list of keys (for multi-key rotation).
     Supports comma-separated values ... Filter out obvious placeholders"

and a wrong answer has two costs: a misplaced key is retried forever (a dead key at the
head of the pool starves every good one), and a placeholder that survives means the
rotator spends a call on `placeholder-key` before reaching a real one.

The clause pins the four properties the rotator depends on:

* `{}` / missing key -> `[]` (not `[""]`);
* values are split on commas and **each key is stripped** (a `" a , b "` env var is a
  common shape);
* blank fragments are dropped (`"a,,b"` -> `["a", "b"]`);
* anything starting with `placeholder` is filtered out.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.secrets_loader import get_key_pool

#: (secrets, key_name). The rule is checked by the clause below.
_CASES: tuple[tuple[dict[str, str], str], ...] = (
    ({}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": ""}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "   "}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "k1"}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "k1,k2,k3"}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": " k1 , k2 "}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "k1,,k2"}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "k1,,,"}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "placeholder-key"}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "placeholder-1,real-key"}, "GEMINI_API_KEY"),
    ({"GEMINI_API_KEY": "real-key,placeholder-x"}, "GEMINI_API_KEY"),
    ({"ANTHROPIC_API_KEY": "a1,a2"}, "ANTHROPIC_API_KEY"),
    ({"GEMINI_API_KEY": "k1"}, "SOME_OTHER_KEY"),
)


def _ensures_key_pool(args, _kwargs, result) -> bool:
    secrets, key_name = args[0], args[1]
    if not isinstance(result, list):
        return False
    if not all(isinstance(k, str) for k in result):
        return False
    raw = secrets.get(key_name, "") or ""
    if not raw.strip():
        return result == []
    # Every entry must be a non-empty, stripped, non-placeholder fragment of the raw value.
    for key in result:
        if not key or key != key.strip():
            return False
        if key.startswith("placeholder"):
            return False
        if key not in [p.strip() for p in raw.split(",")]:
            return False
    # Nothing usable may be dropped: every non-placeholder fragment must be present.
    expected = [
        p.strip() for p in raw.split(",") if p.strip() and not p.strip().startswith("placeholder")
    ]
    return result == expected


KEY_POOL_CONTRACT = Contract(
    name="get_key_pool",
    requires=None,
    ensures=_ensures_key_pool,
    cases=_CASES,
)


def test_the_key_pool_contract_holds():
    assert KEY_POOL_CONTRACT.check(get_key_pool) == len(_CASES)


def test_a_missing_or_blank_value_gives_an_empty_pool():
    """Not `[""]`: a rotation loop over one empty key would call the provider with ""."""
    assert get_key_pool({}, "GEMINI_API_KEY") == []
    assert get_key_pool({"GEMINI_API_KEY": ""}, "GEMINI_API_KEY") == []
    assert get_key_pool({"GEMINI_API_KEY": " , , "}, "GEMINI_API_KEY") == []


def test_comma_separated_values_are_split_and_stripped():
    assert get_key_pool({"K": "a,b,c"}, "K") == ["a", "b", "c"]
    assert get_key_pool({"K": " a , b "}, "K") == ["a", "b"]


def test_blank_fragments_are_dropped():
    assert get_key_pool({"K": "a,,b"}, "K") == ["a", "b"]
    assert get_key_pool({"K": "a,,,"}, "K") == ["a"]


def test_placeholders_are_filtered():
    assert get_key_pool({"K": "placeholder-key"}, "K") == []
    assert get_key_pool({"K": "placeholder-1,real"}, "K") == ["real"]
    assert get_key_pool({"K": "real,placeholder-x"}, "K") == ["real"]


def test_the_contract_refuses_two_broken_bodies():
    def keeps_placeholders(secrets, key_name):
        """The rotator would burn a call on a placeholder before a real key."""
        raw = secrets.get(key_name, "")
        return [k.strip() for k in raw.split(",") if k.strip()] if raw else []

    def does_not_strip(secrets, key_name):
        """`" a , b "` gives `[" a ", " b "]` -- the provider rejects the whitespace."""
        raw = secrets.get(key_name, "")
        return [k for k in raw.split(",") if k] if raw else []

    def truncates_to_the_first_key(secrets, key_name):
        """The discriminating body, and why the first falsification passed.

        `keeps_placeholders` is caught by the placeholder rule and `does_not_strip` by
        the strip rule, so deleting the "nothing usable may be dropped" check left all
        seven tests green. THIS body satisfies every per-entry rule -- stripped,
        non-empty, not a placeholder, a fragment of the value -- and silently drops the
        rest of the pool, so only the completeness check refuses it.
        """
        keys = get_key_pool(secrets, key_name)
        return keys[:1]

    assert truncates_to_the_first_key({"K": "a,b,c"}, "K") == ["a"], "the body must truncate"

    for broken in (keeps_placeholders, does_not_strip, truncates_to_the_first_key):
        try:
            KEY_POOL_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_key_pool, KEY_POOL_CONTRACT)
    assert wrapped({"K": "a,b"}, "K") == ["a", "b"]
    assert getattr(wrapped, "__wrapped__", None) is get_key_pool
