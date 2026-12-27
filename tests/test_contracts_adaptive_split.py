"""R434: two-hundred-and-twenty-sixth contract -- `analysis.adaptive_model_params.
compute_adaptive_split`, the Arlot & Celisse variance-optimized train fraction.

The docstring states:

    test_frac = c / sqrt(n_eff), clamped to [0.10, 0.30].
    Returns Train fraction in [0.70, 0.90].

and records the R145 correction (the sentence "Default 0.85 when n_eff is
moderate (~200)" was FALSE -- 0.85 is reached at n_eff=400, because 3.0/sqrt(n)
hits 0.15 only there).

The body: `c = _SPLIT_C.get(model_type, 2.5)`; `test_frac = c / sqrt(max(n_eff,
4))` -- the **max(n_eff, 4) floor** keeps tiny/zero/negative n_eff from
misbehaving; clamped [0.10, 0.30]; returns `round(1.0 - test_frac, 3)`.

Measured and pinned:

* `_SPLIT_C` table keystones: tree c=3.0, garch 2.5, kalman/var 2.0, lstm 3.5,
  transformer 4.0, baseline 1.5; unknown -> 2.5 (the garch value);
* tree: n_eff=100 -> **0.7** (upper clamp 0.10 + round), 200 -> **0.788**,
  400 -> **0.85** (the R145 anchor), 2000 -> **0.9** (lower clamp);
* the floor: n_eff=9, 4, 1, 0.0, -5 all give tree -> **0.7** (clamp binds before
  the ratio matters; 0.0 would raise ZeroDivisionError without the floor);
* default model at 200 -> **0.788** (c=2.5 -> 2.5/sqrt(200)=0.1768);
  unknown 'svm' at 200 -> **0.823** (same c=2.5 default);
* transformer at 1000 -> **0.874** (4/31.62=0.1265), lstm at 1000 -> **0.889**
  (3.5/31.62=0.1107), baseline at 1000 -> **0.9** (1.5/31.62=0.0474 -> lower
  clamp), kalman at 1600 -> **0.9** (2/40=0.05 -> lower clamp).

**Discriminating cases:** the per-model c values, the [0.10, 0.30] clamps (both
dirctions), and the max(n_eff, 4) floor.

NOT pinned here: `compute_confidence_bounds` and the rest of the module.
"""

from __future__ import annotations

import math

import pytest

from operator1.analysis.adaptive_model_params import (
    _SPLIT_C,
    compute_adaptive_split,
)
from operator1.contracts import Contract, ContractViolation


def _expected(n_eff: float, model_type: str = "tree") -> float:
    c = _SPLIT_C.get(model_type, 2.5)
    test_frac = c / math.sqrt(max(n_eff, 4))
    test_frac = max(0.10, min(0.30, test_frac))
    return round(1.0 - test_frac, 3)


_CASES = (
    (100.0, "tree"),
    (200.0, "tree"),
    (400.0, "tree"),
    (2000.0, "tree"),
    (9.0, "tree"),
    (4.0, "tree"),
    (1.0, "tree"),
    (0.0, "tree"),
    (-5.0, "tree"),
    (200.0, "garch"),
    (200.0, "svm"),
    (200.0,),
    (1000.0, "transformer"),
    (1000.0, "lstm"),
    (1000.0, "baseline"),
    (1600.0, "kalman"),
    (1600.0, "var"),
)

SPLIT_CONTRACT = Contract(
    name="compute_adaptive_split",
    requires=None,
    ensures=lambda args, _kwargs, result: result == _expected(*args),
    cases=_CASES,
)


def test_the_split_contract_holds():
    assert SPLIT_CONTRACT.check(compute_adaptive_split) == len(_CASES)


def test_the_tree_anchors_reproduce():
    """The R145-corrected anchors: 0.85 at 400, not 200."""
    assert compute_adaptive_split(100.0, "tree") == 0.7
    assert compute_adaptive_split(200.0, "tree") == 0.788
    assert compute_adaptive_split(400.0, "tree") == 0.85
    assert compute_adaptive_split(2000.0, "tree") == 0.9


def test_the_small_n_eff_floor_clamps_to_the_ceiling():
    assert compute_adaptive_split(9.0, "tree") == 0.7
    assert compute_adaptive_split(4.0, "tree") == 0.7
    assert compute_adaptive_split(1.0, "tree") == 0.7
    assert compute_adaptive_split(0.0, "tree") == 0.7
    assert compute_adaptive_split(-5.0, "tree") == 0.7


def test_the_default_and_unknown_c_are_the_garch_value():
    assert compute_adaptive_split(200.0) == 0.788
    assert compute_adaptive_split(200.0, "garch") == 0.823
    assert compute_adaptive_split(200.0, "svm") == 0.823


def test_the_other_table_models():
    assert compute_adaptive_split(1000.0, "transformer") == 0.874
    assert compute_adaptive_split(1000.0, "lstm") == 0.889
    assert compute_adaptive_split(1000.0, "baseline") == 0.9
    assert compute_adaptive_split(1600.0, "kalman") == 0.9
    assert compute_adaptive_split(1600.0, "var") == 0.9


def test_the_contract_refuses_the_wrong_c_mutation():
    def flat_c(n_eff: float, model_type: str = "tree"):
        """Bad: ignores the per-model constants, always c = 2.5."""
        test_frac = 2.5 / math.sqrt(max(n_eff, 4))
        test_frac = max(0.10, min(0.30, test_frac))
        return round(1.0 - test_frac, 3)

    assert flat_c(200.0, "tree") != compute_adaptive_split(200.0, "tree")
    assert flat_c(1000.0, "transformer") != compute_adaptive_split(1000.0, "transformer")
    try:
        SPLIT_CONTRACT.check(flat_c)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a c table that ignores model complexity.
        pass
    else:
        raise AssertionError("the clause accepted a flat per-model constant")


def test_the_contract_refuses_the_missing_lower_clamp_mutation():
    def no_lower_clamp(n_eff: float, model_type: str = "tree"):
        """Bad: missing the 0.10 lower clamp -- huge train fractions for liquid data."""
        c = _SPLIT_C.get(model_type, 2.5)
        test_frac = c / math.sqrt(max(n_eff, 4))
        return round(1.0 - test_frac, 3)

    assert no_lower_clamp(2000.0, "tree") != compute_adaptive_split(2000.0, "tree")
    try:
        SPLIT_CONTRACT.check(no_lower_clamp)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the 0.10 lower clamp.
        pass
    else:
        raise AssertionError("the clause accepted a body without the lower clamp")


def test_the_contract_refuses_the_missing_n_eff_floor_mutation():
    def no_floor(n_eff: float, model_type: str = "tree"):
        """Bad: missing the max(n_eff, 4) floor -- zero raises ZeroDivisionError."""
        c = _SPLIT_C.get(model_type, 2.5)
        test_frac = c / math.sqrt(n_eff)
        test_frac = max(0.10, min(0.30, test_frac))
        return round(1.0 - test_frac, 3)

    with pytest.raises(ZeroDivisionError):
        no_floor(0.0, "tree")
    assert compute_adaptive_split(0.0, "tree") == 0.7
    try:
        SPLIT_CONTRACT.check(no_floor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body without the n_eff floor.
        pass
    else:
        raise AssertionError("the clause accepted a body without the n_eff floor")
