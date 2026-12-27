"""R440: two-hundred-and-thirty-second contract -- `analysis.survival_timeline.
_map_combined_state`, the (survival_mode, market_regime) -> (state, intensity)
lookup that bridges the rule-based survival modes and the HMM market regimes.

The body has a three-step ladder:

1. **Direct hit** -- `(survival_mode, market_regime)` in `_COMBINED_STATE_MAP`
   (30 entries: 6 survival modes x 5 regimes bull/low_vol/high_vol/bear/
   unknown) -> the mapped `(state, intensity)` tuple;
2. **Regime fallback** -- the pair is not in the map but `(survival_mode,
   "unknown")` is -> the unknown-regime row for that survival mode, with a
   warn-once log keyed on the original pair in `_WARNED_UNMAPPED_KEYS`;
3. **Last resort** -- neither key exists (an unknown survival mode) ->
   `("unknown", 0.5)`, also warn-once.

Measured and pinned:

* direct hits: (normal, bull) -> **("stable_growth", 0.0)**; (normal, unknown)
  -> **("stable_growth", 0.05)**; (both_unprotected, bear) -> **("extreme_crisis",
  1.0)**; (both_protected, bear) -> **("protected_crisis", 0.65)**;
  (country_exposed, high_vol) -> **("country_crisis_severe", 0.6)**;
  (company_only, low_vol) -> **("company_distress_mild", 0.5)**;
* regime fallback: (normal, "sideways") -> **("stable_growth", 0.05)** (the
  unknown row); (company_only, "sideways") -> **("company_distress_mild",
  0.55)**; (normal, "") -> **("stable_growth", 0.05)**;
* complete miss: ("weird", "bull") and ("weird", "sideways") -> **("unknown",
  0.5)**; ("", "") -> **("unknown", 0.5)**;
* the warn-once set records the ORIGINAL key: after the calls above
  `_WARNED_UNMAPPED_KEYS` contains ("weird","bull") and ("normal","sideways"),
  and a repeat call returns the same value without re-warning.

**Discriminating cases:** the direct map rows (the intensity values), the
regime fallback to the unknown row, the last-resort ("unknown", 0.5), and the
warn-once key bookkeeping (the original pair, not the fallback pair).

NOT pinned here: `compute_enriched_survival_timeline` and the rest of the
module.
"""

from __future__ import annotations

from operator1.analysis.survival_timeline import (
    _COMBINED_STATE_MAP,
    _map_combined_state,
)
from operator1.contracts import Contract, ContractViolation


def _expected(survival_mode: str, market_regime: str) -> tuple[str, float]:
    key = (survival_mode, market_regime)
    if key in _COMBINED_STATE_MAP:
        return _COMBINED_STATE_MAP[key]
    fallback_key = (survival_mode, "unknown")
    if fallback_key in _COMBINED_STATE_MAP:
        return _COMBINED_STATE_MAP[fallback_key]
    return ("unknown", 0.5)


_CASES = (
    ("normal", "bull"),
    ("normal", "unknown"),
    ("normal", "low_vol"),
    ("normal", "high_vol"),
    ("normal", "bear"),
    ("company_only", "bull"),
    ("company_only", "low_vol"),
    ("company_only", "high_vol"),
    ("company_only", "bear"),
    ("company_only", "unknown"),
    ("country_protected", "bull"),
    ("country_protected", "bear"),
    ("country_exposed", "bull"),
    ("country_exposed", "high_vol"),
    ("country_exposed", "bear"),
    ("both_unprotected", "bull"),
    ("both_unprotected", "high_vol"),
    ("both_unprotected", "bear"),
    ("both_unprotected", "unknown"),
    ("both_protected", "bull"),
    ("both_protected", "bear"),
    ("normal", "sideways"),
    ("company_only", "sideways"),
    ("normal", ""),
    ("weird", "bull"),
    ("weird", "sideways"),
    ("", ""),
)

COMBINED_CONTRACT = Contract(
    name="_map_combined_state",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_combined_state_contract_holds():
    assert COMBINED_CONTRACT.check(_map_combined_state) == len(_CASES)


def test_the_map_is_the_full_6x5_grid():
    assert len(_COMBINED_STATE_MAP) == 30
    modes = {k[0] for k in _COMBINED_STATE_MAP}
    regimes = {k[1] for k in _COMBINED_STATE_MAP}
    assert len(modes) == 6
    assert regimes == {"bull", "low_vol", "high_vol", "bear", "unknown"}


def test_the_direct_hits_reproduce():
    assert _map_combined_state("normal", "bull") == ("stable_growth", 0.0)
    assert _map_combined_state("normal", "unknown") == ("stable_growth", 0.05)
    assert _map_combined_state("both_unprotected", "bear") == ("extreme_crisis", 1.0)
    assert _map_combined_state("both_protected", "bear") == ("protected_crisis", 0.65)
    assert _map_combined_state("country_exposed", "high_vol") == (
        "country_crisis_severe",
        0.6,
    )
    assert _map_combined_state("company_only", "low_vol") == ("company_distress_mild", 0.5)


def test_the_regime_fallback_uses_the_unknown_row():
    assert _map_combined_state("normal", "sideways") == ("stable_growth", 0.05)
    assert _map_combined_state("company_only", "sideways") == (
        "company_distress_mild",
        0.55,
    )
    assert _map_combined_state("normal", "") == ("stable_growth", 0.05)


def test_the_last_resort_is_unknown_half():
    assert _map_combined_state("weird", "bull") == ("unknown", 0.5)
    assert _map_combined_state("weird", "sideways") == ("unknown", 0.5)
    assert _map_combined_state("", "") == ("unknown", 0.5)


def test_the_warn_once_set_records_the_original_key():
    from operator1.analysis.survival_timeline import _WARNED_UNMAPPED_KEYS

    _WARNED_UNMAPPED_KEYS.discard(("normal", "sideways"))
    _WARNED_UNMAPPED_KEYS.discard(("weird", "bull"))
    _map_combined_state("normal", "sideways")
    _map_combined_state("weird", "bull")
    assert ("normal", "sideways") in _WARNED_UNMAPPED_KEYS
    assert ("weird", "bull") in _WARNED_UNMAPPED_KEYS
    # A repeat call returns the same answer and does not re-add anything new.
    before = set(_WARNED_UNMAPPED_KEYS)
    assert _map_combined_state("weird", "bull") == ("unknown", 0.5)
    assert set(_WARNED_UNMAPPED_KEYS) == before


def test_the_contract_refuses_the_missing_fallback_mutation():
    def no_fallback(survival_mode: str, market_regime: str):
        """Bad: skips the (mode, 'unknown') fallback and goes straight to the
        last resort -- an unmapped regime label loses the survival-mode row."""
        key = (survival_mode, market_regime)
        if key in _COMBINED_STATE_MAP:
            return _COMBINED_STATE_MAP[key]
        return ("unknown", 0.5)

    assert no_fallback("normal", "sideways") != _map_combined_state("normal", "sideways")
    try:
        COMBINED_CONTRACT.check(no_fallback)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the regime fallback.
        pass
    else:
        raise AssertionError("the clause accepted a body without the regime fallback")


def test_the_contract_refuses_the_wrong_last_resort_mutation():
    def wrong_last(survival_mode: str, market_regime: str):
        """Bad: the last resort returns ('unknown', 0.0) instead of 0.5."""
        key = (survival_mode, market_regime)
        if key in _COMBINED_STATE_MAP:
            return _COMBINED_STATE_MAP[key]
        fallback_key = (survival_mode, "unknown")
        if fallback_key in _COMBINED_STATE_MAP:
            return _COMBINED_STATE_MAP[fallback_key]
        return ("unknown", 0.0)

    assert wrong_last("weird", "bull") != _map_combined_state("weird", "bull")
    try:
        COMBINED_CONTRACT.check(wrong_last)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a wrong last-resort intensity.
        pass
    else:
        raise AssertionError("the clause accepted a wrong last-resort tuple")
