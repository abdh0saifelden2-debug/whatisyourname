"""R276: forty-second contract -- `monitoring/provenance._env_subset`, the env allowlist.

The module docstring states the rule and the constant says why it exists:

    "_ENV_ALLOW -- Environment keys worth recording. An allowlist, deliberately -- see
     module doc."
    "_env_subset(): Only allowlisted keys. See the module docstring for why."

The rule is a DENY-by-default: only the six named keys may appear in the recorded
provenance, so a credential that happens to be in `os.environ` (a provider API key, a
database URL) is never written to the append-only provenance JSONL.

The clause pins:

* every key in the subset is in `_ENV_ALLOW`;
* an allowlisted key present in the environment is recorded **with its value**;
* a key NOT in the allowlist is **absent**, even when it is set (the deny direction,
  which is the point: `GEMINI_API_KEY` must never appear);
* an unset allowlisted key is absent (no empty-string entries).

The discriminating case is the deny direction: a body returning `dict(os.environ)`
satisfies "allowlisted keys are present" and leaks every credential.
"""

from __future__ import annotations

import os

from operator1.contracts import Contract, ContractViolation, checked
from operator1.monitoring.provenance import _ENV_ALLOW, _env_subset

#: A secret-looking variable name that must never appear in the provenance record.
_FORBIDDEN = ("GEMINI_API_KEY", "ANTHROPIC_API_KEY", "DATABASE_URL", "AWS_SECRET_ACCESS_KEY")


def _ensures_env_subset(_args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # 1. only allowlisted keys
    if any(k not in _ENV_ALLOW for k in result):
        return False
    # 2. no secret-named key, whatever the allowlist says
    if any("KEY" in k or "SECRET" in k or "PASSWORD" in k for k in result if k not in _ENV_ALLOW):
        return False
    # 3. every entry's value equals the live environment's value
    for k, v in result.items():
        if os.environ.get(k) != v:
            return False
    # 4. an allowlisted key that is set IS recorded
    return all(not (k in os.environ and k not in result) for k in _ENV_ALLOW)


ENV_CONTRACT = Contract(
    name="_env_subset",
    requires=None,
    ensures=_ensures_env_subset,
    cases=((),),
)


def test_the_env_subset_contract_holds():
    assert ENV_CONTRACT.check(_env_subset) == 1


def test_the_allowlist_is_a_small_fixed_tuple():
    """A deliberate allowlist, not the whole environment."""
    assert isinstance(_ENV_ALLOW, tuple)
    assert len(_ENV_ALLOW) == 6, _ENV_ALLOW
    assert len(set(_ENV_ALLOW)) == len(_ENV_ALLOW)


def test_a_secret_env_var_is_never_recorded(monkeypatch):
    """The deny direction: a provider key in the environment stays out of the record."""
    for name in _FORBIDDEN:
        monkeypatch.setenv(name, "SECRET-VALUE-SHOULD-NOT-LEAK")
    sub = _env_subset()
    for name in _FORBIDDEN:
        assert name not in sub, f"{name} leaked into the provenance env subset"


def test_an_allowlisted_var_is_recorded_with_its_value(monkeypatch):
    monkeypatch.setenv("OP1_LOG_FILE", "/tmp/some.log")
    sub = _env_subset()
    assert sub.get("OP1_LOG_FILE") == "/tmp/some.log"


def test_an_unset_allowlisted_var_is_absent(monkeypatch):
    monkeypatch.delenv("OP1_KAGGLE", raising=False)
    sub = _env_subset()
    assert "OP1_KAGGLE" not in sub
    assert all(v != "" for v in sub.values()), sub


def test_every_key_in_the_subset_is_allowlisted():
    sub = _env_subset()
    assert set(sub) <= set(_ENV_ALLOW), set(sub) - set(_ENV_ALLOW)


def test_the_contract_refuses_two_broken_bodies(monkeypatch):
    """An allowlisted var is SET first: otherwise `returns_nothing` looks correct,
    because with nothing allowlisted set, `{}` IS the right answer (measured)."""
    monkeypatch.setenv("OP1_LOG_FILE", "/tmp/falsify.log")

    def records_the_whole_environment() -> dict[str, str]:
        """`dict(os.environ)`: leaks every credential in the process."""
        return dict(os.environ)

    def returns_nothing() -> dict[str, str]:
        """An empty dict: an allowlisted value that was set is lost."""
        return {}

    for broken in (records_the_whole_environment, returns_nothing):
        try:
            ENV_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_env_subset, ENV_CONTRACT)
    assert isinstance(wrapped(), dict)
    assert getattr(wrapped, "__wrapped__", None) is _env_subset
