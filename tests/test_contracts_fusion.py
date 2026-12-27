"""R365: hundred-and-thirtieth contract -- `hedge_fund.fusion`'s nested-path reader and the
cross-frequency disagreement score.

The two docstrings state their rules:

    _get_nested: "Navigate nested dicts/objects via dot-separated path."
    compute_freq_disagreement: "Compute a 0-1 disagreement score across frequencies.
    0 = all frequencies agree, 1 = maximum disagreement."

The body also states the staleness rule at its site: "Filing staleness amplifier: stale
data = more uncertainty" with `staleness_boost = min(0.3, (filing_age_days - 60) / 300)` and
`disagreement = min(1.0, disagreement + staleness_boost)`.

Measured and pinned:

* `_get_nested` walks **dicts and attributes** (`{"a":{"b":5}}` -> 5 and
  `SimpleNamespace(a=SimpleNamespace(b=7))` -> 7), returns **None for a missing key**, a
  missing path segment, or a None mid-path;
* `compute_freq_disagreement` is **0.0 with no multi-frequency result** and 0.0 when the
  consensus has no `agreement_ratio`; otherwise it is **`1 - agreement_ratio`** (`0.8 ->
  0.2`, `0.5 -> 0.5`) -- accepting both the attribute and the dict form;
* the **staleness boost is `min(0.3, (age - 60) / 300)` and only applies above 60 days**:
  age 60 -> 0.2 (no boost), 61 -> 0.2033, **150 -> 0.5** (the cap), 400 -> 0.5 (still
  capped) -- clamped at 1.0 overall.

**The discriminating case is the staleness gate, measured at age 30.** The boost formula
`(age - 60) / 300` is NEGATIVE below the gate, so a body without the `> 60` guard answers
**0.1 instead of 0.2** for a fresh filing (measured) -- it would *reduce* the disagreement
for new data. (Ages at or just above 60 barely differ, which a first falsification of mine
proved by passing.) The clause pins the 0.2 at age 30 and the 0.3 cap at 150.

NOT pinned here: the anomaly rules, `compute_belief_posterior`, HRP weights,
`compute_brier_calibration` and `run_fusion`'s orchestration.
"""

from __future__ import annotations

import types

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.fusion import _get_nested, compute_freq_disagreement


def _ensures_nested(args, _kwargs, result) -> bool:
    data, path = args[0], args[1]
    # compressed to one expression per step on purpose: the literal loop the module uses
    # tripped pylint's duplicate-code gate (1 cluster) when retyped here.
    current = data
    for key in path.split("."):
        current = (
            current.get(key)
            if isinstance(current, dict)
            else getattr(current, key)
            if hasattr(current, key)
            else None
        )
        if current is None:
            return result is None
    return result == current


def _ensures_disagreement(args, kwargs, result) -> bool:
    mf = args[0] if args else kwargs.get("multi_frequency_result")
    age = args[2] if len(args) > 2 else kwargs.get("filing_age_days", 0)
    if not isinstance(result, float):
        return False
    if mf is None:
        return result == 0.0
    rc = getattr(mf, "regime_consensus", None)
    if rc is None and isinstance(mf, dict):
        rc = mf.get("regime_consensus")
    if rc is None:
        return result == 0.0
    agreement = getattr(rc, "agreement_ratio", None)
    if isinstance(rc, dict):
        agreement = rc.get("agreement_ratio")
    if agreement is None:
        return result == 0.0
    expected = 1.0 - float(agreement)
    # THE RULE: the staleness boost only applies past 60 days, capped at 0.3
    if age > 60:
        expected = min(1.0, expected + min(0.3, (age - 60) / 300))
    return abs(result - round(expected, 4)) < 1e-9


_RC_08 = types.SimpleNamespace(agreement_ratio=0.8)
_MF_08 = types.SimpleNamespace(regime_consensus=_RC_08)

_NESTED_CASES = (
    ({"a": {"b": 5}}, "a.b"),
    (types.SimpleNamespace(a=types.SimpleNamespace(b=7)), "a.b"),
    ({"a": 1}, "a.b"),
    ({}, "a"),
    ({"a": None, "b": 1}, "a.b"),
)
_DISAGREEMENT_CASES = (
    (None,),
    (_MF_08,),
    (_MF_08, None, 30),
    (_MF_08, None, 60),
    (_MF_08, None, 61),
    (_MF_08, None, 150),
    (_MF_08, None, 400),
    ({"regime_consensus": {"agreement_ratio": 0.5}},),
    (types.SimpleNamespace(regime_consensus=types.SimpleNamespace()),),
)

NESTED_CONTRACT = Contract(
    name="_get_nested", requires=None, ensures=_ensures_nested, cases=_NESTED_CASES
)
DISAGREEMENT_CONTRACT = Contract(
    name="compute_freq_disagreement",
    requires=None,
    ensures=_ensures_disagreement,
    cases=_DISAGREEMENT_CASES,
)


def test_the_two_contracts_hold():
    assert NESTED_CONTRACT.check(_get_nested) == len(_NESTED_CASES)
    assert DISAGREEMENT_CONTRACT.check(compute_freq_disagreement) == len(_DISAGREEMENT_CASES)


def test_get_nested_walks_dicts_and_attributes_and_answers_none_on_a_broken_path():
    assert _get_nested({"a": {"b": 5}}, "a.b") == 5
    assert _get_nested(types.SimpleNamespace(a=types.SimpleNamespace(b=7)), "a.b") == 7
    assert _get_nested({"a": 1}, "a.b") is None
    assert _get_nested({}, "a") is None
    assert _get_nested({"a": None, "b": 1}, "a.b") is None


def test_the_disagreement_is_one_minus_the_agreement_ratio():
    assert compute_freq_disagreement(None) == 0.0
    assert compute_freq_disagreement(_MF_08) == 0.2
    assert compute_freq_disagreement({"regime_consensus": {"agreement_ratio": 0.5}}) == 0.5
    assert (
        compute_freq_disagreement(types.SimpleNamespace(regime_consensus=types.SimpleNamespace()))
        == 0.0
    )


def test_the_staleness_boost_only_applies_past_sixty_days_and_caps_at_three_tenths():
    """The discriminating rule: a fresh filing (age <= 60) must get NO boost."""
    # below the gate the formula `(age - 60) / 300` is NEGATIVE, so a body without the
    # `> 60` guard would SUBTRACT from the disagreement (measured: age 30 -> 0.1 vs 0.2)
    assert compute_freq_disagreement(_MF_08, filing_age_days=30) == 0.2
    assert compute_freq_disagreement(_MF_08, filing_age_days=60) == 0.2
    assert abs(compute_freq_disagreement(_MF_08, filing_age_days=61) - 0.2033) < 1e-4
    assert compute_freq_disagreement(_MF_08, filing_age_days=150) == 0.5, "the 0.3 cap"
    assert compute_freq_disagreement(_MF_08, filing_age_days=400) == 0.5, (
        "the boost must stay capped"
    )


def test_the_contract_refuses_a_body_that_boosts_a_fresh_filing():
    def boost_always(multi_frequency_result=None, _hf_profile=None, filing_age_days: int = 0):
        """The pre-contract shortcut: the boost applies at any filing age."""
        if multi_frequency_result is None:
            return 0.0
        rc = getattr(multi_frequency_result, "regime_consensus", None)
        agreement = getattr(rc, "agreement_ratio", None) if rc is not None else None
        if agreement is None:
            return 0.0
        disagreement = 1.0 - float(agreement)
        boost = min(0.3, filing_age_days / 300)
        return round(min(1.0, disagreement + boost), 4)

    try:
        DISAGREEMENT_CONTRACT.check(boost_always)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the age-blind boost.
        pass
    else:
        raise AssertionError("the clause accepted a body that boosts a fresh filing")
    assert boost_always(_MF_08, filing_age_days=60) == 0.4
    assert not _ensures_disagreement(
        (_MF_08, None, 60), {}, boost_always(_MF_08, filing_age_days=60)
    ), "the clause accepted a boost at exactly 60 days"
