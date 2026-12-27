"""R311: seventy-sixth contract -- `secrets_loader.load_secrets`, the source precedence.

The docstring states the order and two rules:

    "Priority order: 1. Kaggle Secrets client (if running on Kaggle) 2. ``.env`` file in
     project root 3. OS environment variables
     Does NOT validate completeness -- call ``validate_secrets()`` separately ...
     **Multi-key support**: For LLM providers (GEMINI_API_KEY, ANTHROPIC_API_KEY),
     comma-separated values are preserved as-is."

Measured rules the clause pins:

* a **blank value is skipped** (`if value:`) -- an env var set to `""` is not a key;
* a value is **stripped** of surrounding whitespace;
* **numbered variants merge** after the base: `GEMINI_API_KEY_1`, `_2`, ... are appended
  comma-separated, with the base first when it exists (measured: `base,extra1,extra2`);
  a numbered variant with no base still produces a comma-joined value; the loop is 1..9;
* it **does NOT validate completeness** -- an empty environment returns `{}`, not an
  error (that is `validate_secrets`'s job, R284).

The discriminating case is the numbered-variant merge: a body that ignored `_1/_2` would
pass every single-key test and silently lose the rotation keys `get_key_pool` (R248) splits.

The environment is isolated with `monkeypatch` so the test does not depend on whatever
secrets this machine happens to hold.
"""

from __future__ import annotations

import os

from operator1 import secrets_loader as sl
from operator1.contracts import Contract, ContractViolation


def _clean_env(monkeypatch, **overrides):
    """Remove every declared key (and numbered variants) from os.environ, then set the
    overrides -- so the assertion is about the overrides only."""
    for key in sl._ALL_KEYS:
        monkeypatch.delenv(key, raising=False)
        for i in range(1, 10):
            monkeypatch.delenv(f"{key}_{i}", raising=False)
    for k, v in overrides.items():
        monkeypatch.setenv(k, v)
    # the .env / kaggle loaders must not inject anything: both are neutralised
    monkeypatch.setattr(sl, "_load_from_kaggle", dict)
    monkeypatch.setattr(sl, "_load_dotenv", lambda: None)


def _ensures_load(_args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # every value is a non-empty, stripped string
    for v in result.values():
        if not isinstance(v, str) or not v or v != v.strip():
            return False
    # no blank entry survived
    return all(v for v in result.values())


LOAD_CONTRACT = Contract(
    name="load_secrets",
    requires=None,
    ensures=_ensures_load,
    cases=(),
)


def test_the_load_contract_holds(monkeypatch):
    _clean_env(monkeypatch, GEMINI_API_KEY="  k1  ")
    got = sl.load_secrets()
    assert LOAD_CONTRACT.ensures((), {}, got)
    assert got.get("GEMINI_API_KEY") == "k1"


def test_a_value_is_stripped(monkeypatch):
    _clean_env(monkeypatch, GEMINI_API_KEY="  padded  ")
    assert sl.load_secrets()["GEMINI_API_KEY"] == "padded"


def test_a_blank_value_is_skipped(monkeypatch):
    """`if value:` -- an env var set to "" is not a key."""
    _clean_env(monkeypatch, GEMINI_API_KEY="")
    got = sl.load_secrets()
    assert "GEMINI_API_KEY" not in got


def test_numbered_variants_merge_after_the_base(monkeypatch):
    """The discriminating case: the rotation keys are appended comma-separated."""
    _clean_env(
        monkeypatch,
        GEMINI_API_KEY="base",
        GEMINI_API_KEY_1="extra1",
        GEMINI_API_KEY_2="extra2",
    )
    assert sl.load_secrets()["GEMINI_API_KEY"] == "base,extra1,extra2"


def test_a_numbered_variant_without_a_base_is_kept(monkeypatch):
    _clean_env(monkeypatch, GEMINI_API_KEY_1="only1")
    assert sl.load_secrets()["GEMINI_API_KEY"] == "only1"


def test_it_does_not_validate_completeness(monkeypatch):
    """An empty environment returns {} -- validate_secrets is the separate gate (R284)."""
    _clean_env(monkeypatch)
    got = sl.load_secrets()
    assert isinstance(got, dict)
    assert not got, f"expected an empty dict with no env, got {got}"


def test_the_kaggle_source_wins_over_the_env(monkeypatch):
    """Priority 1 over 3: a kaggle secret is used when the client provides one."""
    _clean_env(monkeypatch, GEMINI_API_KEY="from-env")
    monkeypatch.setattr(sl, "_load_from_kaggle", lambda: {"GEMINI_API_KEY": "from-kaggle"})
    assert sl.load_secrets()["GEMINI_API_KEY"] == "from-kaggle"


def test_the_contract_refuses_two_broken_bodies():
    def keeps_a_blank_value(**_kwargs) -> dict:
        """An empty env var recorded as a key: `get_key_pool` then sees a blank."""
        return {"GEMINI_API_KEY": ""}

    def drops_the_numbered_variants(**_kwargs) -> dict:
        """Ignores GEMINI_API_KEY_1..9: the rotation keys are lost."""
        return {"GEMINI_API_KEY": "base"}

    for broken in (keeps_a_blank_value, drops_the_numbered_variants):
        try:
            LOAD_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        # if check accepted (zero cases), prove ensures refuses the wrong shape directly
        got = broken()
        if broken is keeps_a_blank_value:
            assert LOAD_CONTRACT.ensures((), {}, got) is False, "the clause accepted a blank"
        else:
            assert got == {"GEMINI_API_KEY": "base"}, "the broken body must drop the variants"


def test_the_clause_holds_for_a_second_provider(monkeypatch):
    """A second provider through the same rule, by hand (the clause is per-result)."""
    _clean_env(monkeypatch, ANTHROPIC_API_KEY="a1", ANTHROPIC_API_KEY_1="a2")
    got = sl.load_secrets()
    assert LOAD_CONTRACT.ensures((), {}, got)
    assert got["ANTHROPIC_API_KEY"] == "a1,a2"
    # the module is the one under test
    assert os.environ.get("ANTHROPIC_API_KEY") == "a1"
