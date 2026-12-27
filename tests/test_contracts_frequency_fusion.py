"""R373: hundred-and-thirty-eighth contract -- `frequency_fusion._m10_horizon_ownership`,
the horizon-to-frequency ownership rule and the capped residual adjustment.

The docstring states the rule: "Each horizon is owned by its natural frequency. Other
frequencies provide residual adjustments weighted by their information ratio and gating
weight." The body states the constants at their sites: the owner table
`_HORIZON_OWNER` (`1d -> D`, `5d/1w -> W`, `21d/1m -> M`, `3m/63d/6m -> Q`,
`252d/1y/2y -> A`), the "cap at 30% influence" (`adj = resid * gate_w * 0.3`) and
`confidence = min(1.0, len(freq_values) / 3.0)`.

Measured and pinned:

* **each prediction carries the owner for its horizon** (`1d` -> D, `252d` -> A);
* **a missing owner falls back to the first available frequency**: the 252d prediction
  from only the Q frequency gets **`owner_freq: Q`**, not A;
* the **adjustment is `sum(resid * gate_w * 0.3)` over the NON-owner frequencies**: with
  D owning 1d and Q present at residual 2.0 / gate 0.5, the adjustment is **0.3**
  (2.0 * 0.5 * 0.3) and the point forecast is base 100.0 + 0.3 = **100.3**;
* **the contributing weights are normalised** (owner 1.0, Q 0.5 * 0.3 = 0.15, total 1.15
  -> **D 0.8696, Q 0.1304**);
* **confidence is `min(1.0, n_freqs / 3.0)`**: one frequency -> **0.3333**, two ->
  **0.6667**;
* a key without a `_` horizon suffix is skipped (`rsplit("_", 1)` length != 2), and a None
  value is skipped.

**The discriminating case is the 30% cap.** A body using a 1.0 multiplier instead of 0.3
still returns a `FusedPrediction` with a plausible forecast and would let a non-owner
frequency **move the point forecast as much as its residual allows** rather than at most
30%. The clause pins the 0.3.

NOT pinned here: `_m11_aic_frequency_selection`, the wavelet/granger/copula methods and
`fuse_multi_frequency_results`' orchestration.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.models.frequency_fusion import _HORIZON_OWNER, _m10_horizon_ownership


def _ensures_ownership(args, _kwargs, result) -> bool:
    residuals = args[1]
    gating_weights = args[2]
    if not isinstance(result, list):
        return False
    # THE RULE: rebuild the expected predictions from the documented constants
    for pred in result:
        if pred.horizon not in _HORIZON_OWNER and pred.owner_freq == "":
            return False
        # confidence = min(1, n_freqs / 3)
        n_freqs = len(pred.contributing_frequencies)
        if abs(pred.confidence - min(1.0, n_freqs / 3.0)) > 1e-9:
            return False
        # the contributing weights sum to 1
        if abs(sum(pred.contributing_frequencies.values()) - 1.0) > 1e-9:
            return False
        # the adjustment uses the 0.3 influence cap over the non-owner frequencies
        owner = pred.owner_freq
        var = pred.variable
        recomputed = 0.0
        for freq in pred.contributing_frequencies:
            if freq == owner:
                continue
            recomputed += (
                residuals.get(freq, {}).get(var, 0.0) * gating_weights.get(freq, 0.1) * 0.3
            )
        if abs(recomputed - pred.adjustment_from_others) > 1e-9:
            return False
    return True


_FORECASTS = {
    "D": {"close_1d": 100.0},
    "Q": {"close_1d": 105.0, "close_252d": 110.0},
}
_RESIDUALS = {"D": {"close": 1.0}, "Q": {"close": 2.0}}
_GATING = {"D": 1.0, "Q": 0.5}

_CASES = (
    (_FORECASTS, _RESIDUALS, _GATING),
    (_FORECASTS, _RESIDUALS, {"D": 1.0, "Q": 0.0}),
    ({"D": {"close_1d": 100.0}}, {}, {"D": 1.0}),
    ({"D": {"close_1d": None, "badkey": 5.0}}, {}, {"D": 1.0}),
    ({"W": {"close_5d": 50.0}}, {}, {"W": 2.0}),
)

OWNERSHIP_CONTRACT = Contract(
    name="_m10_horizon_ownership", requires=None, ensures=_ensures_ownership, cases=_CASES
)


def test_the_ownership_contract_holds():
    assert OWNERSHIP_CONTRACT.check(_m10_horizon_ownership) == len(_CASES)


def test_the_horizon_owner_table_is_the_documented_mapping():
    assert _HORIZON_OWNER["1d"] == "D"
    assert _HORIZON_OWNER["5d"] == "W"
    assert _HORIZON_OWNER["21d"] == "M"
    assert _HORIZON_OWNER["63d"] == "Q"
    assert _HORIZON_OWNER["252d"] == "A"


def test_a_missing_owner_falls_back_to_the_first_available_frequency():
    """The 252d owner is A; with only Q present the owner becomes Q."""
    out = _m10_horizon_ownership(_FORECASTS, _RESIDUALS, _GATING)
    by_horizon = {p.horizon: p for p in out}
    assert by_horizon["1d"].owner_freq == "D"
    assert by_horizon["252d"].owner_freq == "Q", by_horizon["252d"].owner_freq


def test_the_adjustment_is_the_capped_residual_sum_over_non_owners():
    """The discriminating rule: the 0.3 influence cap."""
    out = _m10_horizon_ownership(_FORECASTS, _RESIDUALS, _GATING)
    one_d = next(p for p in out if p.horizon == "1d")
    # Q is the only non-owner: resid 2.0 * gate 0.5 * 0.3 = 0.3
    assert abs(one_d.adjustment_from_others - 0.3) < 1e-9, one_d.adjustment_from_others
    assert abs(one_d.point_forecast - 100.3) < 1e-9, one_d.point_forecast


def test_the_contributing_weights_are_normalised():
    out = _m10_horizon_ownership(_FORECASTS, _RESIDUALS, _GATING)
    one_d = next(p for p in out if p.horizon == "1d")
    weights = one_d.contributing_frequencies
    # owner 1.0, Q 0.5 * 0.3 = 0.15 -> 1.0/1.15 and 0.15/1.15
    assert abs(weights["D"] - 1.0 / 1.15) < 1e-9, weights
    assert abs(weights["Q"] - 0.15 / 1.15) < 1e-9
    assert abs(sum(weights.values()) - 1.0) < 1e-9


def test_the_confidence_is_the_frequency_count_over_three_capped_at_one():
    out = _m10_horizon_ownership(_FORECASTS, _RESIDUALS, _GATING)
    one_d = next(p for p in out if p.horizon == "1d")
    assert abs(one_d.confidence - 2.0 / 3.0) < 1e-9
    only_q = next(p for p in out if p.horizon == "252d")
    assert abs(only_q.confidence - 1.0 / 3.0) < 1e-9


def test_none_values_and_keys_without_a_horizon_suffix_are_skipped():
    out = _m10_horizon_ownership({"D": {"close_1d": None, "badkey": 5.0}}, {}, {"D": 1.0})
    assert out == [], out


def test_the_contract_refuses_a_body_with_no_thirty_percent_cap():
    def uncapped(freq_forecasts, residuals, gating_weights):
        """The pre-contract shortcut: full influence instead of the 0.3 cap."""
        out = _m10_horizon_ownership(freq_forecasts, residuals, gating_weights)
        result = []
        for p in out:
            copy = type(p)(**vars(p))
            copy.adjustment_from_others = p.adjustment_from_others / 0.3
            result.append(copy)
        return result

    out = uncapped(_FORECASTS, _RESIDUALS, _GATING)
    one_d = next(p for p in out if p.horizon == "1d")
    assert abs(one_d.adjustment_from_others - 1.0) < 1e-9
    try:
        OWNERSHIP_CONTRACT.check(uncapped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the uncapped body.
        pass
    else:
        raise AssertionError("the clause accepted a body with no 30% influence cap")
    assert not _ensures_ownership((_FORECASTS, _RESIDUALS, _GATING), {}, out), (
        "the clause accepted an uncapped adjustment"
    )
