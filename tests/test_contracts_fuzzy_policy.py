"""R315: eightieth contract -- `_policy_responsiveness` and `FuzzyProtectionResult.to_dict`.

Two more rules from `analysis/fuzzy_protection`:

* `_policy_responsiveness(rate_cut_pct)` -- "Fuzzy membership for central bank emergency
  intervention." Measured: `None` -> 0.0; it uses `abs(rate_cut_pct)`; **three bands**:
  `>= 2.0` -> `min(1.0, 0.8 + 0.1*(cut-2))` (so 2.0 -> 0.8, 4.0 -> 1.0, capped);
  `>= 1.0` -> `0.3 + 0.5*(cut-1)` (1.0 -> 0.3, 1.5 -> 0.55, 2.0 is in the band above);
  `>= 0.25` -> `0.1*(cut-0.25)/0.75` (0.25 -> 0.0, 1.0 -> 0.1 but that is the band above);
  below 0.25 -> 0.0.
* `FuzzyProtectionResult.to_dict()` -- the per-day assessment serialised: the five keys
  `sector_score`, `economic_score`, `policy_score`, `protection_degree` (each rounded to
  **4 decimals**) and the `label` string unchanged.

The discriminating case is the **abs()**: a rate HIKE of the same magnitude is an
emergency intervention too, so `-2.0` must give the same membership as `+2.0`. A body
without `abs` would return 0.0 for every hike.
"""

from __future__ import annotations

from operator1.analysis.fuzzy_protection import (
    FuzzyProtectionResult,
    _policy_responsiveness,
)
from operator1.contracts import Contract, ContractViolation, checked

_CUTS = (None, 0.0, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 10.0)


def _ensures_policy(args, _kwargs, result) -> bool:
    rate = args[0]
    if not isinstance(result, float) or not (0.0 <= result <= 1.0):
        return False
    if rate is None:
        return result == 0.0
    cut = abs(rate)
    if cut >= 2.0:
        return abs(result - min(1.0, 0.8 + 0.1 * (cut - 2.0))) < 1e-12
    if cut >= 1.0:
        return abs(result - (0.3 + 0.5 * (cut - 1.0))) < 1e-12
    if cut >= 0.25:
        return abs(result - (0.1 * (cut - 0.25) / 0.75)) < 1e-12
    return result == 0.0


POLICY_CONTRACT = Contract(
    name="_policy_responsiveness",
    requires=None,
    ensures=_ensures_policy,
    cases=(*tuple((c,) for c in _CUTS), (-2.0,), (-1.5,), (-0.5,)),
)


def _result() -> FuzzyProtectionResult:
    return FuzzyProtectionResult(
        sector_score=0.123456789,
        economic_score=0.5,
        policy_score=0.25,
        protection_degree=0.5,
        label="moderately_protected",
    )


def _ensures_result_dict(args, _kwargs, result) -> bool:
    obj = args[0]
    if not isinstance(result, dict):
        return False
    expected = {
        "sector_score",
        "economic_score",
        "policy_score",
        "protection_degree",
        "label",
    }
    if set(result) != expected:
        return False
    return (
        result["sector_score"] == round(obj.sector_score, 4)
        and result["economic_score"] == round(obj.economic_score, 4)
        and result["policy_score"] == round(obj.policy_score, 4)
        and result["protection_degree"] == round(obj.protection_degree, 4)
        and result["label"] == obj.label
    )


RESULT_DICT_CONTRACT = Contract(
    name="to_dict",
    requires=None,
    ensures=_ensures_result_dict,
    cases=((_result(),),),
)


def test_the_policy_contract_holds():
    assert POLICY_CONTRACT.check(_policy_responsiveness) == len(POLICY_CONTRACT.cases)


def test_the_result_dict_contract_holds():
    assert RESULT_DICT_CONTRACT.check(FuzzyProtectionResult.to_dict) == len(
        RESULT_DICT_CONTRACT.cases
    )


def test_the_policy_bands_hit_their_anchors():
    assert _policy_responsiveness(None) == 0.0
    assert _policy_responsiveness(0.25) == 0.0
    assert abs(_policy_responsiveness(0.5) - 0.0333) < 1e-4
    assert abs(_policy_responsiveness(1.0) - 0.3) < 1e-12
    assert abs(_policy_responsiveness(1.5) - 0.55) < 1e-12
    assert abs(_policy_responsiveness(2.0) - 0.8) < 1e-12
    assert abs(_policy_responsiveness(3.0) - 0.9) < 1e-12
    assert _policy_responsiveness(4.0) == 1.0


def test_the_policy_membership_is_capped_at_one():
    assert _policy_responsiveness(10.0) == 1.0
    assert _policy_responsiveness(100.0) == 1.0


def test_a_rate_hike_is_treated_as_the_same_magnitude_as_a_cut():
    """The discriminating case: `abs(rate_cut_pct)`."""
    for magnitude in (0.5, 1.0, 1.5, 2.0, 3.0):
        assert _policy_responsiveness(-magnitude) == _policy_responsiveness(magnitude), magnitude


def test_the_result_dict_has_the_five_keys_and_rounds_the_scores():
    got = _result().to_dict()
    assert set(got) == {
        "sector_score",
        "economic_score",
        "policy_score",
        "protection_degree",
        "label",
    }
    assert got["sector_score"] == 0.1235
    assert got["label"] == "moderately_protected"


def test_the_contract_refuses_two_broken_bodies():
    def no_abs(rate_cut_pct):
        """Without abs: a rate hike returns 0.0."""
        if rate_cut_pct is None:
            return 0.0
        cut = rate_cut_pct
        if cut >= 2.0:
            return min(1.0, 0.8 + 0.1 * (cut - 2.0))
        if cut >= 1.0:
            return 0.3 + 0.5 * (cut - 1.0)
        if cut >= 0.25:
            return 0.1 * (cut - 0.25) / 0.75
        return 0.0

    def dict_drops_the_label(result: FuzzyProtectionResult) -> dict:
        """The label is the human-readable verdict; dropping it breaks the report."""
        d = result.to_dict()
        del d["label"]
        return d

    for broken, contract in (
        (no_abs, POLICY_CONTRACT),
        (dict_drops_the_label, RESULT_DICT_CONTRACT),
    ):
        try:
            contract.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_policy_responsiveness, POLICY_CONTRACT)
    assert wrapped(2.0) == 0.8
    assert getattr(wrapped, "__wrapped__", None) is _policy_responsiveness
