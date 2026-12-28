"""R485: two-hundred-and-seventy-seventh contract -- `operator1.models.
pid_controller`: `PIDController.state`, `create_pid_bank`,
`compute_pid_adjustment`.

**TWO DEFECTS FOUND AND FIXED (R485).**

1. **`.state` mutated the controller on a read.** The property called
   `self.update(self._prev_error)` to fill `output`, so every read appended to
   the error history, bumped `_n_updates`, moved the integral and returned a
   different value each time (measured: `_n_updates` 3 -> 4 -> 5 over two
   reads; `output` 1.24 -> 1.27). `output` is now the multiplier last computed
   by `update()`, cached in `_last_output` (1.0 before any update and after
   `reset()`), so `.state` is a pure read.
2. **`create_pid_bank` ignored WHICH variable it was scaling.** Its body looped
   over every value of `tier_weights` and kept the last, so (a) every variable
   got the same scale regardless of tier and (b) the result depended on the
   dict's insertion order -- measured: `{"tier1": 0.5, "tier5": 0.05}` gives
   `kp 0.4`, the same dict reversed gives `0.6`. Production passes
   `{"tier1": 20.0, ..., "tier5": 20.0}`, where every value > 0.25, so all
   variables silently got the "important" 1.2 scale. Fixed: a `_tier_scale`
   helper plus an optional `variable_tiers` mapping (variable -> tier key) so
   the weight is looked up per variable; the caller
   (`models/forecasting.py:6292`) now passes it.

Measured and pinned:

* `.state`: after three `update()` calls, two reads leave `_n_updates` at 3,
  report the same `output` (1.23) and the same history length; after `reset()`
  `output` is 1.0 and `n_updates` 0;
* `create_pid_bank(["a","b"], tier_weights={"tier1":0.5,"tier5":0.05},
  variable_tiers={"a":"tier1","b":"tier5"})` -> **kp 0.6 for a, 0.4 for b**,
  and the same with the weights dict reversed (order-independent);
* without `variable_tiers` (the old signature) every controller keeps scale 1.0;
* `compute_pid_adjustment` still feeds `update()` once per variable and returns
  a `PIDBankResult` with the mean/max/min multipliers.

**Discriminating cases:** `.state` must not change `_n_updates` (pre-fix: it
did), and the two variables in the bank must get DIFFERENT scales (pre-fix:
both 0.4 or both 0.6 depending on dict order).

NOT pinned here: the gain constants (DEFAULT_KP/KI/KD).
"""

from __future__ import annotations

import numpy as np

from operator1.models.pid_controller import (
    PIDController,
    compute_pid_adjustment,
    create_pid_bank,
)

_W = {"tier1": 0.5, "tier5": 0.05}
_VT = {"a": "tier1", "b": "tier5"}


def _state_is_pure() -> bool:
    c = PIDController(variable="x")
    for e in (0.1, 0.2, 0.3):
        c.update(e)
    n = c._n_updates
    s1 = c.state
    s2 = c.state
    return c._n_updates == n and s1.output == s2.output and s1.output == 1.23


def _bank_scales() -> bool:
    bank = create_pid_bank(["a", "b"], tier_weights=_W, variable_tiers=_VT)
    return abs(bank["a"].kp - 0.6) < 1e-9 and abs(bank["b"].kp - 0.4) < 1e-9


def _bank_order_independent() -> bool:
    w_rev = dict(reversed(list(_W.items())))
    b1 = create_pid_bank(["a", "b"], tier_weights=_W, variable_tiers=_VT)
    b2 = create_pid_bank(["a", "b"], tier_weights=w_rev, variable_tiers=_VT)
    return all(abs(b1[k].kp - b2[k].kp) < 1e-12 for k in ("a", "b"))


def test_the_state_property_is_a_pure_read():
    c = PIDController(variable="x")
    for e in (0.1, 0.2, 0.3):
        c.update(e)
    n_before = c._n_updates
    s1 = c.state
    s2 = c.state
    assert c._n_updates == n_before, "reading .state mutated the controller"
    assert s1.output == s2.output, "two reads returned different outputs"
    assert s1.output == 1.23
    assert len(s1.error_history) == len(s2.error_history)


def test_the_state_after_reset():
    c = PIDController(variable="x")
    c.update(0.5)
    c.reset()
    s = c.state
    assert s.n_updates == 0
    assert s.output == 1.0
    assert s.error_history == []


def test_the_bank_scales_per_variable():
    bank = create_pid_bank(["a", "b"], tier_weights=_W, variable_tiers=_VT)
    assert abs(bank["a"].kp - 0.6) < 1e-9
    assert abs(bank["b"].kp - 0.4) < 1e-9
    assert bank["a"].kp != bank["b"].kp


def test_the_bank_is_order_independent():
    w_rev = dict(reversed(list(_W.items())))
    b1 = create_pid_bank(["a", "b"], tier_weights=_W, variable_tiers=_VT)
    b2 = create_pid_bank(["a", "b"], tier_weights=w_rev, variable_tiers=_VT)
    assert abs(b1["a"].kp - b2["a"].kp) < 1e-12
    assert abs(b1["b"].kp - b2["b"].kp) < 1e-12


def test_the_bank_without_variable_tiers_keeps_scale_one():
    bank = create_pid_bank(["a", "b"], tier_weights=_W)
    base_kp = PIDController(variable="a").kp
    assert abs(bank["a"].kp - base_kp) < 1e-12
    assert abs(bank["b"].kp - base_kp) < 1e-12


def test_the_adjustment_still_computes():
    bank = create_pid_bank(["close", "revenue"], tier_weights=_W, variable_tiers=_VT)
    res = compute_pid_adjustment(bank, {"close": 0.2, "revenue": -0.1})
    assert res.n_variables == 2
    assert np.isfinite(res.mean_multiplier)
    assert len(res.states) == 2


def test_the_contract_refuses_the_state_mutation():
    """The pre-fix .state called update() inside the property."""

    def old_state(c: PIDController):
        return c.update(c._prev_error) if c._n_updates > 0 else 1.0

    c = PIDController(variable="x")
    for e in (0.1, 0.2, 0.3):
        c.update(e)
    n_before = c._n_updates
    _ = old_state(c)
    # the old behaviour: a read incremented the counter
    assert c._n_updates == n_before + 1
    # the real property does not
    assert _state_is_pure()


def test_the_contract_refuses_the_shared_scale_mutation():
    """The pre-fix creation loop kept the LAST tier weight for every variable."""

    def old_bank(variables, kp=0.5, tier_weights=None):
        out = {}
        for var in variables:
            scale = 1.0
            if tier_weights:
                for weight in tier_weights.values():
                    if weight > 0.25:
                        scale = 1.2
                    elif weight > 0.15:
                        scale = 1.0
                    else:
                        scale = 0.8
            out[var] = PIDController(variable=var, kp=kp * scale)
        return out

    bank = old_bank(["a", "b"], tier_weights=_W)
    # the old bug: both variables share ONE scale (0.4 in this dict order)
    assert abs(bank["a"].kp - bank["b"].kp) < 1e-12
    w_rev = dict(reversed(list(_W.items())))
    bank_rev = old_bank(["a", "b"], tier_weights=w_rev)
    # and the shared scale changes with the dict order
    assert abs(bank["a"].kp - bank_rev["a"].kp) > 1e-6
    # the fixed bank does not have that property
    assert _bank_scales() and _bank_order_independent()
