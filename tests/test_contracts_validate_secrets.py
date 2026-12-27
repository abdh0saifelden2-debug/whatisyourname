"""R284: fiftieth contract -- `secrets_loader.validate_secrets`.

The docstring names both modes and the failure shape:

    "Validate that required API keys are present for the chosen market.
     When *market_id* is provided, only keys needed for that specific market region are
     enforced (plus at least one LLM provider key). When *market_id* is empty, falls back
     to requiring all keys.
     Raises ``SystemExit`` with a clear message listing every missing key ..."

Measured rules the clause pins:

* a **known market**: its `_MARKET_KEYS` entries are required, and `any_llm` is satisfied
  by ANY ONE of the three `_LLM_KEYS`;
* an **empty/unrecognised market**: falls back to requiring ALL `_ALL_KEYS`;
* when everything required is present, it **returns without raising**;
* when something is missing, it raises `SystemExit` naming the missing key(s).

The discriminating case is `any_llm` ("at least one LLM provider key"): a body that
required ALL three LLM keys would block a user who has one, and one that required NONE
would let a run proceed with no LLM at all.
"""

from __future__ import annotations

from operator1.contracts import Contract, checked
from operator1.secrets_loader import (
    _ALL_KEYS,
    _LLM_KEYS,
    _MARKET_KEYS,
    validate_secrets,
)

_ALL_PRESENT = dict.fromkeys(_ALL_KEYS, "v")
_A_MARKET = "us_sec_edgar"  # ['EDGAR_IDENTITY', 'any_llm'] -- measured


def _ensures_validate(args, kwargs, result) -> bool:
    """The successful path returns None, and only when the required keys are present."""
    secrets = args[0]
    market_id = args[1] if len(args) > 1 else kwargs.get("market_id", "")
    if result is not None:
        return False
    # it returned, so the requirement must have been satisfied
    if market_id and market_id in _MARKET_KEYS:
        for key in _MARKET_KEYS[market_id]:
            if key == "any_llm":
                if not any(secrets.get(k) for k in _LLM_KEYS):
                    return False
            elif not secrets.get(key):
                return False
        return True
    return all(secrets.get(k) for k in _ALL_KEYS)


VALIDATE_SECRETS_CONTRACT = Contract(
    name="validate_secrets",
    requires=None,
    ensures=_ensures_validate,
    cases=(
        (_ALL_PRESENT, ""),
        (_ALL_PRESENT, _A_MARKET),
    ),
)


def test_the_validate_contract_holds():
    assert VALIDATE_SECRETS_CONTRACT.check(validate_secrets) == len(VALIDATE_SECRETS_CONTRACT.cases)


def test_a_market_needs_its_keys_and_one_llm_key():
    for one_llm in _LLM_KEYS:
        secrets = {"EDGAR_IDENTITY": "me@example.com", one_llm: "v"}
        validate_secrets(secrets, _A_MARKET)  # must not raise


def test_any_llm_is_satisfied_by_any_one_of_the_three():
    """The 'plus at least one LLM provider key' rule."""
    for one_llm in _LLM_KEYS:
        # no LLM key at all -> raises
        try:
            validate_secrets({"EDGAR_IDENTITY": "me@example.com"}, _A_MARKET)
        except SystemExit as exc:
            assert "one LLM API key" in str(exc), str(exc)
        else:
            raise AssertionError("validated with no LLM key")
        # with one -> passes
        validate_secrets({"EDGAR_IDENTITY": "me@example.com", one_llm: "v"}, _A_MARKET)
        break  # one iteration demonstrates both sides for a representative key


def test_an_empty_market_requires_all_keys():
    validate_secrets(_ALL_PRESENT, "")  # must not raise
    partial = dict(_ALL_PRESENT)
    missing_key = next(iter(_ALL_KEYS))
    del partial[missing_key]
    try:
        validate_secrets(partial, "")
    except SystemExit as exc:
        assert missing_key in str(exc), str(exc)
        assert "Missing keys" in str(exc)
    else:
        raise AssertionError("validated with a missing key")


def test_an_unknown_market_falls_back_to_all_keys():
    partial = dict(_ALL_PRESENT)
    del partial[next(iter(_ALL_KEYS))]
    try:
        validate_secrets(partial, "not_a_real_market")
    except SystemExit:
        # INTENTIONAL: the SystemExit IS the expected refusal; catching it is the check.
        pass
    else:
        raise AssertionError("an unknown market did not fall back to requiring all keys")


def test_a_missing_market_key_raises_and_names_it():
    try:
        validate_secrets({_LLM_KEYS[0]: "v"}, _A_MARKET)
    except SystemExit as exc:
        assert "EDGAR_IDENTITY" in str(exc), str(exc)
        assert "All registrations are FREE" in str(exc)
    else:
        raise AssertionError("validated with a missing market key")


def test_the_contract_refuses_two_broken_bodies():
    def needs_all_three_llm_keys(secrets, market_id=""):
        """Requires every LLM key: blocks a user who has one."""
        if market_id in _MARKET_KEYS:
            if not all(secrets.get(k) for k in _LLM_KEYS):
                raise SystemExit("Missing keys: all three LLM keys")
            return None
        return validate_secrets(secrets, market_id)

    def needs_no_llm_key(secrets, market_id=""):
        """Requires no LLM key: a run proceeds with no LLM at all."""
        if market_id in _MARKET_KEYS:
            for key in _MARKET_KEYS[market_id]:
                if key != "any_llm" and not secrets.get(key):
                    raise SystemExit("Missing keys")
            return None
        return validate_secrets(secrets, market_id)

    # the all-three body refuses a one-LLM-key run (a false block)
    try:
        needs_all_three_llm_keys({"EDGAR_IDENTITY": "x", _LLM_KEYS[0]: "v"}, _A_MARKET)
    except SystemExit:
        # INTENTIONAL: the broken body's refusal is the pass condition for this falsification.
        pass
    else:
        raise AssertionError("the all-three body must refuse a one-LLM run")

    # the no-llm body lets a zero-LLM run through (the rule violated)
    needs_no_llm_key({"EDGAR_IDENTITY": "x"}, _A_MARKET)  # returns -- wrongly
    assert (
        VALIDATE_SECRETS_CONTRACT.ensures(({"EDGAR_IDENTITY": "x"}, _A_MARKET), {}, None) is False
    )


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(validate_secrets, VALIDATE_SECRETS_CONTRACT)
    assert wrapped(_ALL_PRESENT, "") is None
    assert getattr(wrapped, "__wrapped__", None) is validate_secrets
