"""R423: two-hundred-and-fifteenth contract -- `analysis.adaptive_model_params.
compute_confidence_bounds`, the adaptive confidence clip bounds derived from an empirical
coverage estimate.

The docstring states the inputs, the three method types and the return shape:

    empirical_coverage: Fraction of held-out values within predicted intervals.
    method_type: "mar" for Missing At Random path, "mnar" for Missing Not At Random,
                 "gain" for adversarial imputation.
    Returns (lower_bound, upper_bound) for confidence clipping.

The body states the two bounds at their sites: **upper = min(0.95, empirical_coverage *
1.05)** ("slightly above empirical coverage (optimistic ceiling)") and **lower from a map**
(mar 0.05, mnar 0.10, gain 0.10, vae 0.05, anything else 0.05); both returned rounded to
3 dp.

Measured and pinned:

* **the upper is the coverage scaled by 1.05, capped at 0.95** \u2014 measured: coverage
  0.90 -> **0.945**, 0.98 -> 0.95 (the cap), 1.0 -> 0.95, 0.5 -> 0.525;
* **the lower comes from the method map** \u2014 mar -> **0.05**, mnar -> **0.10**,
  gain -> **0.10**, vae -> **0.05**, and an unknown method -> **0.05** (the map default);
* the defaults are `(0.05, 0.945)` for coverage 0.90 and `"mar"`;
* both bounds are **rounded to 3 dp** and the pair is a tuple of floats.

**The discriminating case is the 0.95 ceiling.** A body returning the raw
`empirical_coverage * 1.05` returns **1.029** for coverage 0.98 where the real body caps at
**0.95**; a confidence clip bound above 1.0 is not a probability. The clause pins the cap.

**The second discriminating case is the method map.** A body using a single 0.05 lower for
every method returns `(0.05, 0.945)` for `"mnar"` where the real body returns **0.10**; the
docstring names the three method types, so the clause pins each.

**RECORDED LIMIT (pinned) \u2014 coverage 0.0 gives an inverted pair:** measured,
`compute_confidence_bounds(0.0)` returns **(0.05, 0.0)** \u2014 the lower is above the
upper because the lower does not scale with the coverage. Recorded as measured behaviour
rather than changed: a coverage of exactly 0 is outside the calibration the function is
called with (the caller passes a held-out coverage), and changing the lower bound would
move every clip for the real coverage range. The clause pins the measured pair.

NOT pinned here: `compute_conflict_event_score`, `compute_transition_halflife` (R422),
`compute_garman_klass_factor` (R421), `compute_pid_gains` (R420) and the rest of the module.
"""

from __future__ import annotations

from operator1.analysis.adaptive_model_params import compute_confidence_bounds
from operator1.contracts import Contract, ContractViolation

_LOWER_MAP = {"mar": 0.05, "mnar": 0.10, "gain": 0.10, "vae": 0.05}


def _expected(empirical_coverage: float = 0.90, method_type: str = "mar") -> tuple[float, float]:
    upper = min(0.95, empirical_coverage * 1.05)
    lower = _LOWER_MAP.get(method_type, 0.05)
    return round(lower, 3), round(upper, 3)


_CASES = (
    (0.90, "mar"),
    (0.90, "mnar"),
    (0.90, "gain"),
    (0.90, "vae"),
    (0.90, "other"),
    (0.50, "mar"),
    (1.0, "mar"),
    (0.98, "mnar"),
    (0.0, "mar"),
    (),
)

BOUNDS_CONTRACT = Contract(
    name="compute_confidence_bounds",
    requires=None,
    ensures=lambda args, _kwargs, result: tuple(result) == _expected(*args),
    cases=_CASES,
)


def test_the_bounds_contract_holds():
    assert BOUNDS_CONTRACT.check(compute_confidence_bounds) == len(_CASES)


def test_the_upper_is_coverage_times_1_05_capped_at_0_95():
    assert compute_confidence_bounds(0.90, "mar") == (0.05, 0.945)
    assert compute_confidence_bounds(0.98, "mnar") == (0.10, 0.95)
    assert compute_confidence_bounds(1.0, "mar") == (0.05, 0.95)
    assert compute_confidence_bounds(0.50, "mar") == (0.05, 0.525)


def test_the_lower_comes_from_the_method_map():
    assert compute_confidence_bounds(0.90, "mar")[0] == 0.05
    assert compute_confidence_bounds(0.90, "mnar")[0] == 0.10
    assert compute_confidence_bounds(0.90, "gain")[0] == 0.10
    assert compute_confidence_bounds(0.90, "vae")[0] == 0.05
    assert compute_confidence_bounds(0.90, "other")[0] == 0.05


def test_the_defaults_and_the_3dp_round():
    assert compute_confidence_bounds() == (0.05, 0.945)
    lower, upper = compute_confidence_bounds(0.90, "mar")
    assert round(lower, 3) == lower and round(upper, 3) == upper


def test_a_zero_coverage_gives_the_recorded_inverted_pair():
    """RECORDED: the lower does not scale with the coverage, so 0.0 inverts the pair."""
    lower, upper = compute_confidence_bounds(0.0, "mar")
    assert (lower, upper) == (0.05, 0.0)
    assert lower > upper


def test_the_contract_refuses_an_uncapped_upper():
    def uncapped(empirical_coverage: float = 0.90, method_type: str = "mar"):
        """The broken shape: no 0.95 ceiling, so a 0.98 coverage returns 1.029."""
        lower = _LOWER_MAP.get(method_type, 0.05)
        return round(lower, 3), round(empirical_coverage * 1.05, 3)

    got = uncapped(0.98, "mnar")
    assert got == (0.1, 1.029), got
    try:
        BOUNDS_CONTRACT.check(uncapped)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the uncapped upper.
        pass
    else:
        raise AssertionError("the clause accepted an uncapped upper bound")


def test_the_contract_refuses_a_single_lower_for_every_method():
    def flat_lower(empirical_coverage: float = 0.90, method_type: str = "mar"):
        """The broken shape: the method map collapsed to one 0.05 lower."""
        return 0.05, round(min(0.95, empirical_coverage * 1.05), 3)

    assert flat_lower(0.90, "mnar") == (0.05, 0.945)
    assert compute_confidence_bounds(0.90, "mnar") == (0.10, 0.945)
    try:
        BOUNDS_CONTRACT.check(flat_lower)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the method-blind lower.
        pass
    else:
        raise AssertionError("the clause accepted a single lower for every method")
