"""R334: ninety-ninth contract -- `retroactive_calibration`: the sector strategicness
blend, the MC sensitivity sign rule and the proxy-confidence bounds.

The module docstring states the design ("After Step 6 temporal models have run, this
module uses their outputs (walk-forward scores, Sobol indices, copula results, forecast
metrics) to calibrate the weight matrices that were initially set to fixed defaults ...
D1. **GDP-Weighted Sector Strategicness** (Leontief 1936) ... D9. **Sobol First-Order
Indices** (Sobol 1993): MC variable sensitivity from already-computed sensitivity
analysis"), and the two functions state their formulas:

    confidence(proxy) = product(interp_conf(source_i)) * derivative_penalty
    sensitivity(var) = sign(correlation(var, return)) * sobol_S1(var)

Measured and pinned:

* `calibrate_sector_strategicness` **returns the static baseline unchanged** when fewer
  than 3 linked caches are given (the 17-entry `_STATIC_BASELINE`), and otherwise blends
  **60% static + 40% concentration** (`min(concentration*3, 1)`) clamped to
  `[0.05, 1.0]` and rounded to 3 places -- all-energy peers give energy **0.91**
  (`0.6*0.85 + 0.4*1.0`), a mixed set gives technology **0.58**;
* `calibrate_mc_sensitivities` returns **`None`** without a Sobol result or a non-empty
  `first_order`, skips a NaN index, keeps only the four target variables, and **signs
  each index by the correlation of the variable with returns** (measured +0.25 for a
  positive correlation and **-0.25** for a negated return series);
* `calibrate_proxy_confidence` clamps every proxy to **`[0.10, 0.95]`**, rounds to 3
  places, and returns `{}` when no source data is present.

**The discriminating case is the sensitivity SIGN.** A body that returned the raw Sobol
index still produces a dict of the right shape and length, and would report a variable
that **moves against returns as if it moved with them** -- inverting every MC sensitivity
for a negatively-correlated variable. The clause pins the sign.

NOT pinned here: the Sobol computation itself (it is an input), the 3-cache minimum and
the 60/40 blend weights (documented in the code), and the other calibrators
(D2/D3/D4/D5/D7/D8), whose inputs are walk-forward and copula results.
"""

from __future__ import annotations

import types

import numpy as np
import pandas as pd

from operator1.analysis.retroactive_calibration import (
    _STATIC_BASELINE,
    calibrate_mc_sensitivities,
    calibrate_proxy_confidence,
    calibrate_sector_strategicness,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=60, freq="D")


def _cache(sign: float = 1.0) -> pd.DataFrame:
    rng = np.random.default_rng(0)
    ratio = rng.normal(1.5, 0.3, 60)
    returns = sign * ratio * 0.01 + rng.normal(0, 0.001, 60)
    return pd.DataFrame(
        {"current_ratio": ratio, "return_1d": returns, "debt_to_equity_abs": ratio * 2},
        index=_INDEX,
    )


def _sobol(first_order: dict | None) -> object:
    return types.SimpleNamespace(first_order=first_order)


def _ensures_sector(args, _kwargs, result) -> bool:
    linked = args[1] if len(args) > 1 else None
    if not isinstance(result, dict):
        return False
    if not linked or len(linked) < 3:
        return result == _STATIC_BASELINE
    # THE RULE: 60% static + 40% concentration, clamped to [0.05, 1.0]
    if not all(0.05 <= v <= 1.0 for v in result.values()):
        return False
    for name, value in _STATIC_BASELINE.items():
        if name not in result:
            return False
        if abs(result[name] - value) > 1e-9 and name not in _sectors_of(linked):
            return False
    return True


def _sectors_of(linked: dict[str, pd.DataFrame]) -> set[str]:
    found: set[str] = set()
    for cache in linked.values():
        for col in ("sector", "industry"):
            if col in cache.columns:
                vals = cache[col].dropna()
                if not vals.empty:
                    found.add(str(vals.iloc[0]).lower())
                    break
    return found


def _ensures_mc(args, _kwargs, result) -> bool:
    sobol = args[0]
    cache = args[1]
    if sobol is None:
        return result is None
    first_order = getattr(sobol, "first_order", None)
    if not first_order:
        return result is None
    if result is None:
        return True
    if not isinstance(result, dict):
        return False
    ret_col = "return_1d" if "return_1d" in cache.columns else "equity_change_rate"
    for var, value in result.items():
        if var not in {"current_ratio", "debt_to_equity_abs", "fcf_yield", "drawdown_252d"}:
            return False
        s1 = first_order.get(var)
        if s1 is None:
            return False
        sign = 1.0
        if var in cache.columns and ret_col in cache.columns:
            aligned = pd.DataFrame({"var": cache[var], "ret": cache[ret_col]}).dropna()
            if len(aligned) > 10:
                corr = float(aligned.corr().iloc[0, 1])
                if not np.isnan(corr):
                    sign = 1.0 if corr >= 0 else -1.0
        # THE RULE: the Sobol index is SIGNED by the return correlation
        if abs(value - round(sign * float(s1), 4)) > 1e-9:
            return False
    return True


def _ensures_proxy(args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    # every confidence is clamped into the documented band
    return all(0.10 <= v <= 0.95 for v in result.values())


_LINKED_ALL_ENERGY = {
    f"p{i}": pd.DataFrame({"sector": ["energy"] * 5}, index=_INDEX[:5]) for i in range(6)
}
_LINKED_MIXED = {
    f"p{i}": pd.DataFrame({"sector": ["technology" if i % 2 else "energy"] * 5}, index=_INDEX[:5])
    for i in range(6)
}

_SECTOR_CONTRACT = Contract(
    name="calibrate_sector_strategicness",
    requires=None,
    ensures=_ensures_sector,
    cases=(
        ("energy", None),
        ("energy", {"a": pd.DataFrame()}),
        ("energy", _LINKED_ALL_ENERGY),
        ("energy", _LINKED_MIXED),
    ),
)
_MC_CONTRACT = Contract(
    name="calibrate_mc_sensitivities",
    requires=None,
    ensures=_ensures_mc,
    cases=(
        (None, _cache()),
        (_sobol({}), _cache()),
        (_sobol({"current_ratio": 0.25, "debt_to_equity_abs": 0.1}), _cache()),
        (_sobol({"current_ratio": 0.25}), _cache(sign=-1.0)),
        (_sobol({"current_ratio": float("nan")}), _cache()),
    ),
)
_PROXY_CONTRACT = Contract(
    name="calibrate_proxy_confidence",
    requires=None,
    ensures=_ensures_proxy,
    cases=(
        (pd.DataFrame({"x": [1, 2, 3]}),),
        (_cache(),),
    ),
)


def test_the_three_contracts_hold():
    assert _SECTOR_CONTRACT.check(calibrate_sector_strategicness) == 4
    assert _MC_CONTRACT.check(calibrate_mc_sensitivities) == 5
    assert _PROXY_CONTRACT.check(calibrate_proxy_confidence) == 2


def test_fewer_than_three_peers_returns_the_static_baseline():
    assert calibrate_sector_strategicness("energy", None) == _STATIC_BASELINE
    assert calibrate_sector_strategicness("energy", {"a": pd.DataFrame()}) == _STATIC_BASELINE
    assert len(_STATIC_BASELINE) == 17


def test_the_sector_blend_is_sixty_forty_and_clamped():
    got = calibrate_sector_strategicness("energy", _LINKED_ALL_ENERGY)
    assert abs(got["energy"] - 0.91) < 1e-9, got["energy"]
    assert got["defense"] == 1.0
    mixed = calibrate_sector_strategicness("energy", _LINKED_MIXED)
    assert abs(mixed["technology"] - 0.58) < 1e-9, mixed["technology"]
    assert all(0.05 <= v <= 1.0 for v in mixed.values())


def test_the_mc_sensitivity_needs_a_sobol_result_and_skips_nan():
    assert calibrate_mc_sensitivities(None, _cache()) is None
    assert calibrate_mc_sensitivities(_sobol({}), _cache()) is None
    got = calibrate_mc_sensitivities(_sobol({"current_ratio": float("nan")}), _cache())
    assert got is None, "a NaN first-order index was not skipped"


def test_the_mc_sensitivity_is_signed_by_the_return_correlation():
    """R334: the sign rule. A negated return series must flip the sensitivity."""
    positive = calibrate_mc_sensitivities(_sobol({"current_ratio": 0.25}), _cache(sign=1.0))
    negative = calibrate_mc_sensitivities(_sobol({"current_ratio": 0.25}), _cache(sign=-1.0))
    assert positive == {"current_ratio": 0.25}, positive
    assert negative == {"current_ratio": -0.25}, negative


def test_the_mc_sensitivity_keeps_only_the_four_target_variables():
    got = calibrate_mc_sensitivities(
        _sobol({"current_ratio": 0.2, "close": 0.9, "not_a_var": 0.5}), _cache()
    )
    assert got == {"current_ratio": 0.2}, got


def test_proxy_confidence_is_clamped_into_the_documented_band():
    assert calibrate_proxy_confidence(pd.DataFrame({"x": [1, 2, 3]})) == {}
    got = calibrate_proxy_confidence(_cache())
    assert all(0.10 <= v <= 0.95 for v in got.values())


def test_the_contract_refuses_a_body_that_returns_the_unsigned_sobol_index():
    def unsigned(sobol_result, cache: pd.DataFrame) -> dict[str, float] | None:
        """The pre-contract shortcut: `s1` with no sign from the return correlation."""
        if sobol_result is None:
            return None
        first_order = getattr(sobol_result, "first_order", None)
        if not first_order:
            return None
        out = {}
        for var in ("current_ratio", "debt_to_equity_abs", "fcf_yield", "drawdown_252d"):
            s1 = first_order.get(var)
            if s1 is not None and not np.isnan(s1):
                out[var] = round(float(s1), 4)
        return out or None

    cache = _cache(sign=-1.0)
    sobol = _sobol({"current_ratio": 0.25})
    try:
        _MC_CONTRACT.check(unsigned)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unsigned body.
        pass
    else:
        raise AssertionError("the clause accepted an unsigned Sobol sensitivity")
    assert not _ensures_mc((sobol, cache), {}, unsigned(sobol, cache)), (
        "the clause accepted +0.25 for a negatively-correlated variable"
    )
