"""R484: two-hundred-and-seventy-sixth contract -- `operator1.models.
hierarchical_reconciliation`: `_build_temporal_summing_matrix`,
`_estimate_covariance`, `reconcile_temporal_forecasts` -- and the stage 7.4.7
caller.

**THREE DEFECTS FOUND AND FIXED (R484): the reconciliation could never compute.**

1. **Shape contradiction.** `_build_temporal_summing_matrix` built the
   PERIOD-level textbook matrix: for `["A","Q","M"]` that is **17 x 12**
   (1 annual + 4 quarterly + 12 monthly rows, 12 bottom periods). But
   `reconcile_temporal_forecasts` passes **one forecast per level**, so
   `base_vector` has 3 entries. The guard
   `W.shape[0] == S.shape[0] == len(base_vector)` was therefore **never true**
   (17 != 3; measured for all four frequency combinations: 5x4/2, 13x12/2,
   16x12/2, 17x12/3), and the function returned its input **unchanged** for
   every call. Measured: `{"A": 1000, "Q": 260, "M": 90}` came back identical.
   The matrix is now level-level: `n_bottom / n_periods` per row --
   `[12, 3, 1]` for A/Q/M, `[4, 1]` for A/Q.
2. **Covariance dimensioned by observation count.** `_estimate_covariance`
   returned `np.eye(n)` with `n = sum(len(r) ...)` -- the number of
   RESIDUALS (17 for [A,Q,M]) -- whereas `P = (S'WS)^{-1} S'W^{-1}` needs W in
   base-vector order (one row per level). It now sizes by `levels` (passed by
   the caller), so `ols`/`wls_var`/`mint_shrink` all answer
   **n_levels x n_levels**.
3. **The caller read attributes that do not exist and discarded the result.**
   `stage7_integration.run_7_4_7_hierarchical_reconciliation` did
   `hasattr(result, "forecasts")` and `hasattr(result, "residuals")`, but
   `steps.multi_frequency_runner.FrequencyResult` declares neither (it carries
   `forecast_summary`, `{"{var}_{h}": value}`). `forecasts` stayed empty for
   every frequency, the sub-stage always logged "Not enough frequencies for
   reconciliation (0)", and `reconciled` was never stored anywhere.

Measured and pinned after the fix:

* `_build_temporal_summing_matrix(["A","Q","M"])` -> **3 x 1, [12, 3, 1]**;
  `["A","Q"]` -> **2 x 1, [4, 1]**; `["A","M"]` -> [12, 1]; `["Q","M"]` -> [3, 1];
* `_estimate_covariance({}, levels=["A","Q","M"])` -> 3x3 identity; with
  residuals {A: [10, 12], Q: [3, 4]} and method mint_shrink -> **2x2**;
* `reconcile_temporal_forecasts({"A": 1000, "Q": 260, "M": 90})` ->
  **A 1002.857, Q 250.714, M 83.571**, and it is now **coherent**:
  `A == 4 * Q` and `A == 12 * M` (to 1e-6);
* the caller, run with a state double whose results carry `forecast_summary`:
  it reconciles and stores `{"A": {...1002.353...}, "Q": {...250.588...}}` in
  the new `state.reconciliation_result` field.

**Discriminating cases:** the matrix shape (3x1, not 17x12), the covariance
dimension (3x3, not 1x1/17x17), and the reconciled values (pre-fix: the input
came back unchanged).

NOT pinned here: whether the wider pipeline consumes `reconciliation_result`.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.freq_constants import PERIODS_PER_YEAR
from operator1.models.hierarchical_reconciliation import (
    _build_temporal_summing_matrix,
    _estimate_covariance,
    reconcile_temporal_forecasts,
)

_AQM = ["A", "Q", "M"]
_AQ = ["A", "Q"]
_AM = ["A", "M"]
_QM = ["Q", "M"]

_SUM_CASES = (
    (_AQM, [12.0, 3.0, 1.0]),
    (_AQ, [4.0, 1.0]),
    (_AM, [12.0, 1.0]),
    (_QM, [3.0, 1.0]),
)

_SUM_CONTRACT = Contract(
    name="_build_temporal_summing_matrix",
    requires=None,
    ensures=lambda args, _kwargs, result: _sum_ok(result, args[0]),
    cases=tuple((c[0],) for c in _SUM_CASES),
)


def _sum_ok(result, freqs) -> bool:
    expected = next(c[1] for c in _SUM_CASES if c[0] is freqs)
    # level-level: one row per frequency, one column (the bottom level)
    return result.shape == (len(freqs), 1) and np.allclose(result.ravel(), expected)


_COV_CONTRACT = Contract(
    name="_estimate_covariance",
    requires=None,
    ensures=lambda args, _kwargs, result: _cov_ok(result, args),
    cases=(
        ({}, "ols", _AQM),
        ({"A": [10.0, 12.0], "Q": [3.0, 4.0]}, "mint_shrink", _AQ),
        ({"A": [10.0, 12.0], "Q": [3.0, 4.0]}, "wls_var", _AQ),
    ),
)


def _cov_ok(result, args) -> bool:
    _residuals, _method, levels = args
    return result.shape == (len(levels), len(levels))


_FORECASTS = {
    "A": {"revenue": {"1": 1000.0}},
    "Q": {"revenue": {"1": 260.0}},
    "M": {"revenue": {"1": 90.0}},
}


def test_the_summing_matrix_contract_holds():
    assert _SUM_CONTRACT.check(_build_temporal_summing_matrix) == len(_SUM_CASES)


def test_the_matrix_is_level_level_not_period_level():
    S = _build_temporal_summing_matrix(_AQM)
    assert S.shape == (3, 1)
    assert np.allclose(S.ravel(), [12.0, 3.0, 1.0])
    # a per-period textbook matrix would be 17 x 12 for A/Q/M
    assert S.shape != (17, 12)
    for freqs in (_AQ, _AM, _QM):
        s = _build_temporal_summing_matrix(freqs)
        assert s.shape == (len(freqs), 1)


def test_the_factors_come_from_periods_per_year():
    for freqs in (_AQM, _AQ, _AM, _QM):
        S = _build_temporal_summing_matrix(freqs).ravel()
        periods = [PERIODS_PER_YEAR[f] for f in freqs]
        n_bottom = max(periods)
        assert np.allclose(S, [n_bottom / p for p in periods])


def test_the_covariance_contract_holds():
    assert _COV_CONTRACT.check(_estimate_covariance) == 3


def test_the_covariance_is_level_by_level():
    assert _estimate_covariance({}, method="ols", levels=_AQM).shape == (3, 3)
    W = _estimate_covariance({"A": [10.0, 12.0], "Q": [3.0, 4.0]}, levels=_AQ)
    assert W.shape == (2, 2)
    Wv = _estimate_covariance({"A": [10.0, 12.0], "Q": [3.0, 4.0]}, method="wls_var", levels=_AQ)
    assert Wv.shape == (2, 2)


def test_the_reconciled_values_are_coherent():
    out = reconcile_temporal_forecasts(_FORECASTS)
    a = out["A"]["revenue"]["1"]
    q = out["Q"]["revenue"]["1"]
    m = out["M"]["revenue"]["1"]
    assert abs(a - 1002.8571428571427) < 1e-6
    assert abs(q - 250.7142857142857) < 1e-6
    assert abs(m - 83.57142857142857) < 1e-6
    # additive coherence: annual == 4 quarters == 12 months
    assert abs(a - 4 * q) < 1e-6
    assert abs(a - 12 * m) < 1e-6


def test_the_reconciliation_is_no_longer_a_noop():
    out = reconcile_temporal_forecasts(_FORECASTS)
    assert out["A"]["revenue"]["1"] != 1000.0
    assert out != _FORECASTS


def test_the_caller_reads_the_forecast_summary():
    from operator1.stages.stage7_integration import run_7_4_7_hierarchical_reconciliation

    class _Freq:
        def __init__(self, summary):
            self.forecast_summary = summary

    class _State:
        multi_frequency_result = SimpleNamespace(available=True)

        def __init__(self):
            self.reconciliation_result = None

        def list_mf_results(self):
            return ["A", "Q"]

        def load_mf_result(self, freq):
            return {
                "A": _Freq({"revenue_1": 1000.0}),
                "Q": _Freq({"revenue_1": 260.0}),
            }[freq]

    st = _State()
    run_7_4_7_hierarchical_reconciliation(st)
    assert st.reconciliation_result is not None
    assert abs(st.reconciliation_result["A"]["revenue"]["1"] - 1002.3529411764705) < 1e-6
    assert abs(st.reconciliation_result["Q"]["revenue"]["1"] - 250.58823529411762) < 1e-6


def test_the_contract_refuses_the_period_level_matrix_mutation():
    def period_level(frequencies):
        """Bad: the pre-fix per-period matrix -- (1+nQ+nM) x nM."""
        periods = [PERIODS_PER_YEAR.get(f, 1) for f in frequencies]
        n_bottom = max(periods)
        rows = []
        for n_periods in periods:
            if n_periods == n_bottom:
                for i in range(n_bottom):
                    row = np.zeros(n_bottom)
                    row[i] = 1.0
                    rows.append(row)
            else:
                group_size = n_bottom // n_periods
                for g in range(n_periods):
                    row = np.zeros(n_bottom)
                    row[g * group_size : (g + 1) * group_size] = 1.0
                    rows.append(row)
        return np.array(rows)

    S = period_level(_AQM)
    assert S.shape == (17, 12)  # the shape that never matched
    try:
        _SUM_CONTRACT.check(period_level)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unreachable shape.
        pass
    else:
        raise AssertionError("the clause accepted the 17x12 period-level matrix")


def test_the_contract_refuses_the_observation_sized_covariance_mutation():
    def by_observation(residuals, method="mint_shrink", levels=None):
        """Bad: the pre-fix sizing -- eye(sum(len(r)))"""
        n = sum(len(r) for r in residuals.values()) or 1
        return np.eye(n)

    W = by_observation({"A": [10.0, 12.0], "Q": [3.0, 4.0]}, levels=_AQ)
    assert W.shape == (4, 4)  # 4 residuals, not 2 levels
    try:
        _COV_CONTRACT.check(by_observation)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the observation-sized covariance.
        pass
    else:
        raise AssertionError("the clause accepted the observation-sized covariance")
