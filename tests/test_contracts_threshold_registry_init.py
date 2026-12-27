"""R460: two-hundred-and-fifty-second contract -- `analysis.threshold_registry.
init_registry`, the one-shot initialiser of the global threshold singleton.

The body:

* builds a fresh `ThresholdRegistry(base_config=..., sector=..., adaptive_
  thresholds=..., company_adjustments=...)`;
* **assigns it to the module global `_registry`** and returns that SAME object;
* `get_registry()` afterwards returns the same instance (the singleton);
* `reset_registry()` sets the global back to `None`.

Measured and pinned (with the module's global saved and restored):

* `init_registry()` -> a `ThresholdRegistry`; `_registry is` the returned object;
* its survival thresholds at defaults: **current_ratio_lt 1.0,
  debt_to_equity_abs_gt 3.0**; `_sector` defaults to "";
* `init_registry(sector="Technology")` -> the returned object IS the new global
  and `_sector == "Technology"`;
* after `reset_registry()`, `_registry is None`, and a re-init assigns a new
  global again.

**Discriminating cases:** the global-assignment identity (`_registry is`
returned), the default thresholds, and the sector plumbing.

NOT pinned here: `get_registry`, `reset_registry` and the rest of the module.
"""

from __future__ import annotations

import operator1.analysis.threshold_registry as tr
from operator1.analysis.threshold_registry import init_registry
from operator1.contracts import Contract, ContractViolation


def _matches(result) -> bool:
    if type(result).__name__ != "ThresholdRegistry":
        return False
    if tr._registry is not result:
        return False
    if result.survival.current_ratio_lt != 1.0:
        return False
    if result.survival.debt_to_equity_abs_gt != 3.0:
        return False
    return result._sector == ""


_CASES = ((),)

INIT_CONTRACT = Contract(
    name="init_registry",
    requires=None,
    ensures=lambda _args, _kwargs, result: _matches(result),
    cases=_CASES,
)


def test_the_init_registry_contract_holds():
    saved = tr._registry
    try:
        assert INIT_CONTRACT.check(init_registry) == len(_CASES)
    finally:
        tr._registry = saved


def test_the_global_is_the_returned_object():
    saved = tr._registry
    try:
        reg = init_registry()
        assert tr._registry is reg
        assert tr.get_registry() is reg
    finally:
        tr._registry = saved


def test_the_default_thresholds():
    saved = tr._registry
    try:
        reg = init_registry()
        assert reg.survival.current_ratio_lt == 1.0
        assert reg.survival.debt_to_equity_abs_gt == 3.0
        assert reg._sector == ""
    finally:
        tr._registry = saved


def test_the_sector_is_plumbed():
    saved = tr._registry
    try:
        reg = init_registry(sector="Technology")
        assert tr._registry is reg
        assert reg._sector == "Technology"
    finally:
        tr._registry = saved


def test_the_reset_then_reinit():
    saved = tr._registry
    try:
        tr.reset_registry()
        assert tr._registry is None
        reg = init_registry()
        assert tr._registry is reg
    finally:
        tr._registry = saved


def test_the_contract_refuses_the_no_global_assignment_mutation():
    def no_global():
        """Bad: returns a registry without assigning the module global."""
        return tr.ThresholdRegistry()

    got = no_global()
    assert tr._registry is not got
    try:
        INIT_CONTRACT.check(no_global)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse a body that skips the global assignment.
        pass
    else:
        raise AssertionError("the clause accepted a body without the global assignment")


def test_the_contract_refuses_the_plain_registry_mutation():
    def plain_registry():
        """Bad: assigns a ThresholdRegistry built with a non-default base config
        (the current_ratio threshold is 0.7 instead of the default 1.0)."""
        reg = tr.ThresholdRegistry(
            base_config={"survival_thresholds": {"current_ratio": 0.7}},
            sector="",
        )
        tr._registry = reg
        return reg

    saved = tr._registry
    try:
        got = plain_registry()
        assert got.survival.current_ratio_lt == 0.7
        assert tr._registry is got
        try:
            INIT_CONTRACT.check(plain_registry)
        except ContractViolation:
            # INTENTIONAL: the clause must refuse a non-default threshold.
            pass
        else:
            raise AssertionError("the clause accepted a non-default threshold")
    finally:
        tr._registry = saved
