"""R323: eighty-eighth contract -- `compute_reverse_stress_test`, and the step
constraint that made every healthy company report "zero shock triggers survival".

The docstring states the question the function answers: "Find the minimum joint shock
that would trigger survival mode. Works backwards from the survival trigger thresholds:
'What is the smallest combination of revenue drop, margin compression, and rate increase
that pushes this company into survival?' Uses scipy.optimize.minimize with SLSQP for
constrained optimization."

**The defect this contract pins.** `_survival_constraint` returned a bare **-1.0 / +1.0
step**. A step function has no gradient, so SLSQP stalled at the starting point with
"Positive directional derivative for linesearch" -- measured, **30/30** random healthy
companies -- and the `if opt.success or opt.fun < 10` fallback then published
`shock_magnitude = 0.0` (and `revenue_shock_pct = 0.0`, `margin_shock_pp = 0.0`). The
report (`report_generator.py:2541-2552`) renders that as a Reverse Stress Test table of
"Revenue +0.0% / Operating margin +0.0 pp / Interest rate +0 pp, Triggers first:
fcf_yield" for a healthy company. **Fixed** by returning the normalised **distance** to
the closest trigger (negative = fires), which keeps the feasible set identical but gives
the solver a slope, and by starting from the largest-shock corner of the box. Measured
after on the same healthy company: revenue **-2.06%**, margin **-19.79 pp**, magnitude
**0.0396**; 29/30 random companies now converge, with 6 distinct magnitudes instead of
one; and the single non-convergence honestly reports "Optimizer did not converge"
instead of a zero.

Pinned here: the result is available with a finite magnitude for a healthy company and
the magnitude is **> 0** (the defect was a 0.0 that meant "already triggering"); the
shocks are **inside the optimizer's bounds** (`revenue in [-50%, 0]`, `margin in
[-20, 0] pp`, `rate in [0, 500]`); a company **already past a trigger** returns
`shock_magnitude ~ 0`; a cache with no revenue or no market cap returns the documented
error and `shock_magnitude = inf`; and `triggered_variable` is one of the three names.

NOT pinned here: the objective's L2 weights (a modelling choice), and the known
fabrication noted in the code at line 464 -- the objective derives cash flow as
`revenue * margin` and never reads the real `operating_cash_flow` column; changing that
would change every reverse-stress result (a model change, rules 6-8).
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.scenario_engine import compute_reverse_stress_test
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=3, freq="D")


def _cache(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


_HEALTHY = _cache(
    revenue=[1e9] * 3,
    operating_margin=[0.30] * 3,
    capex=[1e8] * 3,
    market_cap=[5e9] * 3,
    current_ratio=[3.0] * 3,
    debt_to_equity_abs=[0.2] * 3,
)


def _far_from_every_trigger(cache: pd.DataFrame) -> bool:
    """True when the latest values are comfortably inside every survival threshold."""

    def latest(col, default):
        if col not in cache.columns or not cache[col].notna().any():
            return default
        return float(cache[col].dropna().iloc[-1])

    revenue = latest("revenue", 0.0)
    margin = latest("operating_margin", 0.0)
    capex = abs(latest("capex", 0.0))
    mcap = latest("market_cap", 1.0)
    cr = latest("current_ratio", 2.0)
    dte = latest("debt_to_equity_abs", 1.0)
    if revenue <= 0 or mcap <= 0:
        return False
    fcf_yield = (revenue * max(margin, -0.5) - capex) / max(mcap, 1)
    return fcf_yield > 0.0 and dte < 3.0 and cr > 1.0


def _ensures_reverse(args, _kwargs, result) -> bool:
    if not hasattr(result, "available") or not hasattr(result, "shock_magnitude"):
        return False
    if not result.available:
        # the documented failure shape: an error and an infinite magnitude
        return bool(result.error) and result.shock_magnitude == float("inf")
    if not (result.shock_magnitude >= 0):
        return False
    # THE RULE the R323 fix establishes: a company that is NOWHERE near a trigger needs a
    # real, non-zero shock. The stalled optimizer reported 0.0 here, which reads as "no
    # shock at all triggers survival".
    cache = args[0] if args else None
    if (
        isinstance(cache, pd.DataFrame)
        and _far_from_every_trigger(cache)
        and not (result.shock_magnitude > 0)
    ):
        return False
    # the shocks must stay inside the optimizer's box
    if not (-50.0 <= result.revenue_shock_pct <= 0.0):
        return False
    if not (-20.0 <= result.margin_shock_pp <= 0.0):
        return False
    if not (0.0 <= result.rate_shock_bps <= 500.0):
        return False
    return result.triggered_variable in {"fcf_yield", "operating_margin", "debt_to_equity"}


REVERSE_CONTRACT = Contract(
    name="compute_reverse_stress_test",
    requires=None,
    ensures=_ensures_reverse,
    cases=(
        (_HEALTHY,),
        (_cache(revenue=[1e9] * 3, market_cap=[5e9] * 3),),
        (_cache(x=[1.0, 2.0, 3.0]),),
    ),
)


def test_the_reverse_stress_contract_holds():
    assert REVERSE_CONTRACT.check(compute_reverse_stress_test) == len(REVERSE_CONTRACT.cases)


def test_a_healthy_company_gets_a_real_non_zero_shock():
    """R323: the step constraint returned magnitude 0.0 for every healthy company."""
    got = compute_reverse_stress_test(_HEALTHY)
    assert got.available is True, got.error
    assert got.shock_magnitude > 0, (
        f"a healthy company reported a zero shock (the pre-R323 stall): {got}"
    )
    assert got.margin_shock_pp < 0, "no margin compression was needed to trigger survival"
    assert got.triggered_variable in {"fcf_yield", "operating_margin", "debt_to_equity"}


def test_the_shocks_stay_inside_the_optimizer_box():
    got = compute_reverse_stress_test(_HEALTHY)
    assert -50.0 <= got.revenue_shock_pct <= 0.0
    assert -20.0 <= got.margin_shock_pp <= 0.0
    assert 0.0 <= got.rate_shock_bps <= 500.0


def test_a_company_already_past_a_trigger_needs_no_shock():
    """dte 5.0 > the 3.0 threshold: the answer is legitimately ~0, not an error."""
    got = compute_reverse_stress_test(
        _cache(
            revenue=[1e9] * 3,
            operating_margin=[0.30] * 3,
            capex=[1e8] * 3,
            market_cap=[5e9] * 3,
            current_ratio=[3.0] * 3,
            debt_to_equity_abs=[5.0] * 3,
        )
    )
    assert got.available is True, got.error
    assert got.shock_magnitude < 1e-6


def test_insufficient_data_reports_the_documented_error():
    no_revenue = compute_reverse_stress_test(_cache(x=[1.0, 2.0, 3.0]))
    assert no_revenue.available is False
    assert no_revenue.error == "Insufficient financial data for reverse stress test"
    assert no_revenue.shock_magnitude == float("inf")
    zero_mcap = compute_reverse_stress_test(_cache(revenue=[1e9] * 3, market_cap=[0.0] * 3))
    assert zero_mcap.available is False
    assert zero_mcap.error == "Insufficient financial data for reverse stress test"


def test_the_contract_refuses_a_body_that_reports_a_zero_shock_for_a_healthy_company():
    def stalled_body(cache: pd.DataFrame, thresholds: dict[str, float] | None = None):
        """The pre-R323 body: the SLSQP stall published a zero shock."""
        from operator1.analysis.scenario_engine import ReverseStressResult

        result = ReverseStressResult()
        result.revenue_shock_pct = 0.0
        result.margin_shock_pp = 0.0
        result.rate_shock_bps = 0.0
        result.shock_magnitude = 0.0
        result.triggered_variable = "fcf_yield"
        result.available = True
        return result

    try:
        REVERSE_CONTRACT.check(stalled_body)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the zero-shock body.
        pass
    else:
        raise AssertionError("the clause accepted a zero shock for a healthy company")
    # the rule stated directly: the real function is above zero here
    assert compute_reverse_stress_test(_HEALTHY).shock_magnitude > 0
