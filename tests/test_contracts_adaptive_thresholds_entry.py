"""R330: ninety-fifth contract -- `compute_adaptive_thresholds`' fallback/adaptation
accounting and the three `threshold_set_to_*` views.

The module docstring states the entry point ("Top-level entry point:
``compute_adaptive_thresholds(cache, linked_caches, regime_detector)``") and the
`ThresholdSet` docstring states the fallback promise: "All fields have sensible defaults
matching the current textbook values, so modules can use this as a drop-in replacement
without breaking when peer data is unavailable." The `adapted` field says what it means:
"True if any threshold was adapted from default".

Measured and pinned:

* **the bare call adapts nothing**: with no peers, no FH scores and no detector,
  `adapted` is **False**, `n_peers_available` is 0, and every method recorded is
  `textbook` (this is the "drop-in replacement" promise);
* **peers make it adapt**: 11 peer caches give `adapted=True` and
  `n_peers_available=11`;
* **FH scores make it adapt too**: a 60-point score series gives
  `method="jenks_natural_breaks"` and **4 breaks** (`n_classes - 1`), while the default
  `fh_label_breaks` holds **5** fixed quintile cuts;
* `methods_used` carries one entry per adapted threshold, and every value is a string;
* the three views have the documented shapes: `survival_dict` has the six suffixed keys
  `survival_mode` reads, `mc_dict` has the four `(operator, value)` pairs, and
  `regime_dict` has exactly `distress` and `stressed` with the four keys
  `regime_mixer` reads.

**The discriminating case is the `adapted` flag.** A body that set `adapted=True`
unconditionally still returns a valid `ThresholdSet` with valid views and would tell
`main.py:2781` to **re-run survival flags and hierarchy weights on textbook values** --
a recalibration that changes nothing but reports itself as adapted. The clause pins the
no-adaptation case.

NOT pinned here: the adapted values themselves (they are peer-derived and pinned by
`tests/test_contracts_adaptive_peer_stats.py` and the adaptive-thresholds contract), and
`fh_label_breaks` has no consumer outside this module (measured: no reference in
`operator1/report/` or `operator1/models/`).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_thresholds import (
    ThresholdSet,
    compute_adaptive_thresholds,
    threshold_set_to_mc_dict,
    threshold_set_to_regime_dict,
    threshold_set_to_survival_dict,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=200, freq="D")
_SURVIVAL_KEYS = {
    "current_ratio_lt",
    "debt_to_equity_abs_gt",
    "fcf_yield_lt",
    "drawdown_252d_lt",
}
_MC_KEYS = {"current_ratio", "debt_to_equity_abs", "fcf_yield", "drawdown_252d"}


def _cache(cr: float, dte: float, fcf: float, dd: float) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "current_ratio": np.full(200, cr),
            "debt_to_equity_abs": np.full(200, dte),
            "fcf_yield": np.full(200, fcf),
            "drawdown_252d": np.full(200, dd),
        },
        index=_INDEX,
    )


def _peers() -> dict[str, pd.DataFrame]:
    return {
        f"p{i}": _cache(1.0 + i * 0.1, 1.0 + i * 0.5, 0.01 * i, -0.1 - 0.02 * i)
        for i in range(1, 12)
    }


def _fh_scores() -> pd.Series:
    return pd.Series(np.linspace(10, 90, 60), index=_INDEX[:60])


def _ensures_thresholds(args, kwargs, result) -> bool:
    linked = args[1] if len(args) > 1 else kwargs.get("linked_caches")
    fh = args[3] if len(args) > 3 else kwargs.get("fh_composite_scores")
    if not isinstance(result, ThresholdSet):
        return False
    # `n_peers_available` is the count of peer caches handed in
    if result.n_peers_available != len(linked or {}):
        return False
    # THE RULE: `adapted` is False exactly when every method is the textbook fallback
    methods = set(result.methods_used.values())
    if methods == {"textbook"} and result.adapted is not False:
        return False
    if result.adapted and not methods:
        return False
    # the FH break list is 5 fixed cuts by default, or n_classes - 1 after Jenks
    if not isinstance(result.fh_label_breaks, list) or not result.fh_label_breaks:
        return False
    if fh is not None and len(fh.dropna()) >= 20 and len(result.fh_label_breaks) not in {4, 5}:
        return False
    # the views must be well-formed for any ThresholdSet
    if set(threshold_set_to_survival_dict(result)) != _SURVIVAL_KEYS:
        return False
    if set(threshold_set_to_mc_dict(result)) != _MC_KEYS:
        return False
    regime = threshold_set_to_regime_dict(result)
    if set(regime) != {"distress", "stressed"}:
        return False
    return all(
        set(regime[block]) == {"current_ratio", "debt_to_equity", "drawdown_252d", "cash_ratio"}
        for block in regime
    )


_TARGET = _cache(1.5, 2.0, 0.05, -0.2)

THRESHOLDS_CASES = (
    (_TARGET,),
    (_TARGET, _peers()),
    (_TARGET, None, None, _fh_scores()),
)

ADAPTIVE_CONTRACT = Contract(
    name="compute_adaptive_thresholds",
    requires=None,
    ensures=_ensures_thresholds,
    cases=THRESHOLDS_CASES,
)


def test_the_adaptive_contract_holds():
    assert ADAPTIVE_CONTRACT.check(compute_adaptive_thresholds) == len(THRESHOLDS_CASES)


def test_the_bare_call_adapts_nothing():
    """The 'drop-in replacement' promise: no peer data means textbook values, unadapted."""
    got = compute_adaptive_thresholds(_TARGET)
    assert got.adapted is False
    assert got.n_peers_available == 0
    assert set(got.methods_used.values()) == {"textbook"}, got.methods_used


def test_peers_make_it_adapt_and_count_the_peers():
    got = compute_adaptive_thresholds(_TARGET, _peers())
    assert got.adapted is True
    assert got.n_peers_available == 11
    assert any("peer_percentile" in m for m in got.methods_used.values()), got.methods_used


def test_fh_scores_switch_the_breaks_to_jenks_with_n_minus_one_breaks():
    got = compute_adaptive_thresholds(_TARGET, None, None, _fh_scores())
    assert got.methods_used.get("fh_label_breaks") == "jenks_natural_breaks"
    assert len(got.fh_label_breaks) == 4, got.fh_label_breaks
    assert got.adapted is True


def test_the_default_breaks_are_five_fixed_quintile_cuts():
    got = ThresholdSet()
    assert got.fh_label_breaks == [20.0, 35.0, 50.0, 65.0, 80.0]


def test_the_three_views_have_the_documented_shapes():
    ts = ThresholdSet()
    survival = threshold_set_to_survival_dict(ts)
    assert set(survival) == _SURVIVAL_KEYS
    assert survival["current_ratio_lt"] == 1.0
    mc = threshold_set_to_mc_dict(ts)
    assert set(mc) == _MC_KEYS
    assert mc["current_ratio"] == ("lt", 1.0)
    assert mc["debt_to_equity_abs"] == ("gt", 3.0)
    assert all(isinstance(v, tuple) and len(v) == 2 for v in mc.values())
    regime = threshold_set_to_regime_dict(ts)
    assert set(regime) == {"distress", "stressed"}
    assert set(regime["distress"]) == {
        "current_ratio",
        "debt_to_equity",
        "drawdown_252d",
        "cash_ratio",
    }
    assert regime["distress"]["current_ratio"] == 0.8
    assert regime["stressed"]["current_ratio"] == 1.2


def test_the_contract_refuses_a_body_that_claims_adaptation_without_adapting():
    def always_adapted(cache, linked_caches=None, regime_detector=None, **kwargs):
        """The pre-contract shortcut: `adapted=True` even on the textbook fallback."""
        out = compute_adaptive_thresholds(cache, linked_caches, regime_detector, **kwargs)
        out.adapted = True
        return out

    try:
        ADAPTIVE_CONTRACT.check(always_adapted)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unconditional adapted flag.
        pass
    else:
        raise AssertionError("the clause accepted adapted=True with no adaptation")
    bare = compute_adaptive_thresholds(_TARGET)
    assert bare.adapted is False
    assert not _ensures_thresholds((_TARGET,), {}, always_adapted(_TARGET)), (
        "the clause accepted an unconditional adapted flag"
    )
