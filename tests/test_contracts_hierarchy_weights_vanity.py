"""R443: two-hundred-and-thirty-fifth contract -- `analysis.hierarchy_weights.
_get_weight_vector` and `_apply_vanity_adjustment`, the tier-weight lookup and
the vanity-percentage shift.

`_get_weight_vector(regime, regimes_cfg) -> list[float]`: `regimes_cfg.get(
regime, regimes_cfg.get("normal", {}))` then `.get("weights", [0.2]*5)` and
`weights[:5]`. Measured:

* a known regime -> its configured vector; an unknown regime -> the `normal`
  row (fallback); an empty cfg -> the `[0.2]*5` default;
* a **short** weights list is NOT padded (returns what exists); a **long** one
  is truncated to the first 5; a missing `weights` key -> the default.

`_apply_vanity_adjustment(weights, vanity_pct, regime, vanity_cfg)`:
`threshold = cfg.get("threshold", 10.0)`; returns `weights` unchanged when
`vanity_pct` is NaN or `<= threshold`, and also when `regime == "normal"`
(vanity only shifts in survival regimes); otherwise adds `tier1_delta` (0.05),
`tier4_delta` (-0.02) and `tier5_delta` (-0.03) at indices 0/3/4, clamps each to
`>= 0.0`, then normalises to sum 1.0 when the total is > 0.

Measured and pinned:

* below/at threshold (5.0, 10.0) -> unchanged; NaN -> unchanged; normal regime
  with vanity 50 -> unchanged;
* survival regime with vanity 50 on [0.4, 0.3, 0.15, 0.1, 0.05] -> [0.45, 0.3,
  0.15, 0.08, 0.02] (sum 1.0 so normalisation is a no-op);
* an empty vanity_cfg uses the defaults -> the same [0.45, 0.3, 0.15, 0.08,
  0.02];
* **clamping to zero**: [0.02, 0.4, 0.3, 0.03, 0.02] -> tier5 clamps to 0.0 and
  the rest renormalise -> [0.089744, 0.512821, 0.384615, 0.012821, 0.0];
* **all-zero weights** -> tier1 gets 0.05, the rest clamp to 0 -> normalised ->
  [1.0, 0.0, 0.0, 0.0, 0.0].

**Discriminating cases:** the threshold boundary (at 10.0 unchanged, above
changed), the normal-regime no-op, the clamp-to-zero + renormalise, the all-zero
weights, and the cfg fallback chain.

NOT pinned here: `_entropy_blend_weights`, `compute_hierarchy_weights`.
"""

from __future__ import annotations

import numpy as np

from operator1.analysis.hierarchy_weights import (
    _apply_vanity_adjustment,
    _get_weight_vector,
)
from operator1.contracts import Contract, ContractViolation

_CFG = {
    "normal": {"weights": [0.4, 0.3, 0.15, 0.1, 0.05]},
    "company_survival": {"weights": [0.5, 0.2, 0.15, 0.1, 0.05]},
    "extreme_survival": {"weights": [0.7, 0.1, 0.1, 0.05, 0.05]},
}
_VANITY = {
    "threshold": 10.0,
    "tier1_delta": 0.05,
    "tier4_delta": -0.02,
    "tier5_delta": -0.03,
}
_W = [0.4, 0.3, 0.15, 0.1, 0.05]
_CLAMP_W = [0.02, 0.4, 0.3, 0.03, 0.02]
_ZERO_W = [0.0, 0.0, 0.0, 0.0, 0.0]


def _expected_vector(regime: str, regimes_cfg: dict) -> list[float]:
    preset = regimes_cfg.get(regime, regimes_cfg.get("normal", {}))
    weights = preset.get("weights", [0.2] * 5)
    return weights[:5]


def _expected_vanity(weights, vanity_pct, regime, vanity_cfg) -> list[float]:
    threshold = vanity_cfg.get("threshold", 10.0)
    if np.isnan(vanity_pct) or vanity_pct <= threshold:
        return weights
    if regime == "normal":
        return weights
    tier1_delta = vanity_cfg.get("tier1_delta", 0.05)
    tier4_delta = vanity_cfg.get("tier4_delta", -0.02)
    tier5_delta = vanity_cfg.get("tier5_delta", -0.03)
    adjusted = list(weights)
    adjusted[0] = adjusted[0] + tier1_delta
    adjusted[3] = adjusted[3] + tier4_delta
    adjusted[4] = adjusted[4] + tier5_delta
    adjusted = [max(0.0, w) for w in adjusted]
    total = sum(adjusted)
    if total > 0:
        adjusted = [w / total for w in adjusted]
    return adjusted


_VECTOR_CASES = (
    ("normal", _CFG),
    ("company_survival", _CFG),
    ("extreme_survival", _CFG),
    ("nope", _CFG),
    ("normal", {}),
    ("normal", {"normal": {"weights": [0.5, 0.5]}}),
    ("normal", {"normal": {"weights": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]}}),
    ("normal", {"normal": {}}),
)
_VANITY_CASES = (
    (_W, 5.0, "company_survival", _VANITY),
    (_W, 10.0, "company_survival", _VANITY),
    (_W, 50.0, "company_survival", _VANITY),
    (_W, 50.0, "normal", _VANITY),
    (_W, float("nan"), "company_survival", _VANITY),
    (_W, 50.0, "company_survival", {}),
    (_CLAMP_W, 50.0, "extreme_survival", _VANITY),
    (_ZERO_W, 50.0, "extreme_survival", _VANITY),
)

VECTOR_CONTRACT = Contract(
    name="_get_weight_vector",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected_vector(*args),
    cases=_VECTOR_CASES,
)
VANITY_CONTRACT = Contract(
    name="_apply_vanity_adjustment",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, _expected_vanity(*args)),
    cases=_VANITY_CASES,
)


def _close(a, b) -> bool:
    return len(a) == len(b) and all(abs(x - y) < 1e-12 for x, y in zip(a, b, strict=False))


def test_the_weight_vector_contract_holds():
    assert VECTOR_CONTRACT.check(_get_weight_vector) == len(_VECTOR_CASES)


def test_the_weight_vector_fallbacks():
    assert _get_weight_vector("normal", _CFG) == [0.4, 0.3, 0.15, 0.1, 0.05]
    assert _get_weight_vector("nope", _CFG) == [0.4, 0.3, 0.15, 0.1, 0.05]
    assert _get_weight_vector("normal", {}) == [0.2] * 5
    assert _get_weight_vector("normal", {"normal": {}}) == [0.2] * 5


def test_the_weight_vector_short_and_long_lists():
    assert _get_weight_vector("normal", {"normal": {"weights": [0.5, 0.5]}}) == [0.5, 0.5]
    assert _get_weight_vector(
        "normal", {"normal": {"weights": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6]}}
    ) == [0.1, 0.2, 0.3, 0.4, 0.5]


def test_the_vanity_contract_holds():
    assert VANITY_CONTRACT.check(_apply_vanity_adjustment) == len(_VANITY_CASES)


def test_the_vanity_threshold_and_normal_no_op():
    assert _apply_vanity_adjustment(_W, 5.0, "company_survival", _VANITY) == _W
    assert _apply_vanity_adjustment(_W, 10.0, "company_survival", _VANITY) == _W
    assert _apply_vanity_adjustment(_W, float("nan"), "company_survival", _VANITY) == _W
    assert _apply_vanity_adjustment(_W, 50.0, "normal", _VANITY) == _W


def test_the_vanity_shift_and_defaults():
    assert _close(
        _apply_vanity_adjustment(_W, 50.0, "company_survival", _VANITY),
        [0.45, 0.3, 0.15, 0.08, 0.02],
    )
    assert _close(
        _apply_vanity_adjustment(_W, 50.0, "company_survival", {}),
        [0.45, 0.3, 0.15, 0.08, 0.02],
    )


def test_the_vanity_clamp_and_all_zero():
    got = _apply_vanity_adjustment(_CLAMP_W, 50.0, "extreme_survival", _VANITY)
    assert _close(
        got,
        [0.08974358974358974, 0.5128205128205129, 0.3846153846153846, 0.012820512820512818, 0.0],
    )
    assert _close(
        _apply_vanity_adjustment(_ZERO_W, 50.0, "extreme_survival", _VANITY),
        [1.0, 0.0, 0.0, 0.0, 0.0],
    )


def test_the_contract_refuses_the_no_normalisation_mutation():
    def no_normalise(weights, vanity_pct, regime, vanity_cfg):
        """Bad: clamps but never renormalises to sum 1.0."""
        threshold = vanity_cfg.get("threshold", 10.0)
        if np.isnan(vanity_pct) or vanity_pct <= threshold:
            return weights
        if regime == "normal":
            return weights
        adjusted = list(weights)
        adjusted[0] += vanity_cfg.get("tier1_delta", 0.05)
        adjusted[3] += vanity_cfg.get("tier4_delta", -0.02)
        adjusted[4] += vanity_cfg.get("tier5_delta", -0.03)
        return [max(0.0, w) for w in adjusted]

    assert not _close(
        no_normalise(_CLAMP_W, 50.0, "extreme_survival", _VANITY),
        _apply_vanity_adjustment(_CLAMP_W, 50.0, "extreme_survival", _VANITY),
    )
    try:
        VANITY_CONTRACT.check(no_normalise)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that skips renormalisation.
        pass
    else:
        raise AssertionError("the clause accepted a body without renormalisation")


def test_the_contract_refuses_the_normal_regime_mutation():
    def adjust_in_normal(weights, vanity_pct, regime, vanity_cfg):
        """Bad: applies the vanity shift even in the normal regime."""
        threshold = vanity_cfg.get("threshold", 10.0)
        if np.isnan(vanity_pct) or vanity_pct <= threshold:
            return weights
        adjusted = list(weights)
        adjusted[0] += vanity_cfg.get("tier1_delta", 0.05)
        adjusted[3] += vanity_cfg.get("tier4_delta", -0.02)
        adjusted[4] += vanity_cfg.get("tier5_delta", -0.03)
        adjusted = [max(0.0, w) for w in adjusted]
        total = sum(adjusted)
        return [w / total for w in adjusted] if total > 0 else adjusted

    assert adjust_in_normal(_W, 50.0, "normal", _VANITY) != _apply_vanity_adjustment(
        _W, 50.0, "normal", _VANITY
    )
    try:
        VANITY_CONTRACT.check(adjust_in_normal)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a normal-regime shift.
        pass
    else:
        raise AssertionError("the clause accepted a normal-regime shift")
