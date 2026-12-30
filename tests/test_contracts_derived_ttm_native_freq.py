"""R515: three-hundred-and-eighth contract -- `operator1.features.derived_variables`
`_compute_cash_reality`'s TTM at NATIVE frequency (Q/S).

**DEFECT FOUND AND FIXED (R515): two TTM implementations disagreed on the same
frame, and the Q/S branch used the interpolated-daily helper.**

`_compute_cash_reality` called `_rolling_4q_ttm` for the Q and S branches, while
its sibling `_compute_ttm_and_growth` states the rule for the same concept:

    elif freq == "Q":
        df["revenue_ttm_asof"] = revenue.rolling(4, min_periods=1).sum()

`_rolling_4q_ttm` is the INTERPOLATED-daily helper: it detects a "new quarter" by
a VALUE CHANGE and scales up when it finds fewer than four. On a native Q frame
it therefore counts rows, not quarters.

Measured on the same four-quarter frame `[100, 100, 120, 130]` (a repeated
quarter) at `freq="Q"`:

| column | pre-fix | true |
|---|---|---|
| `revenue_ttm_asof` | 450 (correct) | 450 |
| `free_cash_flow_ttm_asof` | **192** | 184 |

and the early rows were 4x inflated: `fcf_ttm` 160/160/176/192 against a true
40/80/128/184. At `freq="S"` the same split: `revenue_ttm_asof` 230/250 (right)
against `free_cash_flow_ttm_asof` 160/168/176/188 (true 84/104).

Fixed by using the sibling's rule: `rolling(4, min_periods=1).sum()` at Q and
`rolling(2, min_periods=1).sum()` at S. The D/W/M branch keeps `_rolling_4q_ttm`
(that IS interpolated data, and the docstring says so).

Pinned (clause 24 / Rattle): `requires` states the frame has four quarterly rows;
`ensures` states the RULE (the cumulative sum of `ocf - |capex|` over the last 4
rows at Q, 2 at S); the case table includes the repeated-quarter frame that
discriminates; and the last test breaks the body on purpose and requires the
CLAUSE to refuse it.

NOT pinned here: the D/W/M interpolated branch (documented as distorted and
overwritten by fusion) and `fcf_yield`.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features import derived_variables as dv
from operator1.features.derived_variables import compute_derived_variables

_Q_INDEX = pd.date_range("2024-03-31", periods=4, freq="QE")
_S_INDEX = pd.date_range("2024-06-30", periods=4, freq="6ME")


def _frame(index, revenue, ocf, capex) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "close": [100.0] * 4,
            "revenue": revenue,
            "operating_cash_flow": ocf,
            "capex": capex,
            "net_income": [10.0] * 4,
            "ebitda": [20.0] * 4,
            "total_assets": [1000.0] * 4,
            "total_equity": [500.0] * 4,
            "shares_outstanding": [100.0] * 4,
        },
        index=index,
    )


# The discriminating frame: quarter 2 repeats quarter 1's revenue.
_REPEAT_Q = _frame(
    _Q_INDEX, [100.0, 100.0, 120.0, 130.0], [50.0, 50.0, 60.0, 70.0], [-10.0, -10.0, -12.0, -14.0]
)
_DISTINCT_Q = _frame(
    _Q_INDEX, [100.0, 110.0, 120.0, 130.0], [50.0, 55.0, 60.0, 70.0], [-10.0, -11.0, -12.0, -14.0]
)
_REPEAT_S = _frame(
    _S_INDEX, [100.0, 100.0, 120.0, 130.0], [50.0, 50.0, 60.0, 70.0], [-10.0, -10.0, -12.0, -14.0]
)


def _expected_ttm(frame: pd.DataFrame, window: int) -> list[float]:
    """The RULE: cumulative sum of (ocf - |capex|) over the last `window` rows."""
    fcf = frame["operating_cash_flow"] - frame["capex"].abs()
    return [float(v) for v in fcf.rolling(window, min_periods=1).sum()]


def _ensures_ttm(args, _kwargs, result) -> bool:
    """`ensures` states the rule, not a shape.

    At Q the FCF TTM is the rolling-4 sum of (ocf - |capex|); at S the rolling-2
    sum; both with `min_periods=1`. The value must equal that rule row by row.
    """
    frame, freq = args[0], args[1]
    window = 4 if freq == "Q" else 2
    got = [float(v) for v in result["free_cash_flow_ttm_asof"]]
    return got == _expected_ttm(frame, window)


def _requires(frame, freq) -> bool:
    return freq in ("Q", "S") and len(frame) == 4


_CONTRACT = Contract(
    name="_compute_cash_reality",
    requires=_requires,
    ensures=_ensures_ttm,
    cases=(
        (_REPEAT_Q, "Q"),
        (_DISTINCT_Q, "Q"),
        (_REPEAT_S, "S"),
    ),
)


def _run(frame, freq):
    return compute_derived_variables(frame.copy(), freq=freq)


def test_the_contract_holds():
    assert _CONTRACT.check(_run) == 3


def test_a_repeated_quarter_is_still_counted_in_the_q_ttm():
    """The discriminator: pre-fix `free_cash_flow_ttm_asof` was 192 here, not 184."""
    out = _run(_REPEAT_Q, "Q")
    assert out["free_cash_flow_ttm_asof"].iloc[-1] == 184.0
    assert out["free_cash_flow_ttm_asof"].tolist() == [40.0, 80.0, 128.0, 184.0]


def test_the_two_ttm_columns_agree_at_q():
    """Same four quarters: revenue_ttm and fcf_ttm must both be a rolling-4 sum."""
    out = _run(_REPEAT_Q, "Q")
    assert out["revenue_ttm_asof"].tolist() == [100.0, 200.0, 320.0, 450.0]
    assert out["free_cash_flow_ttm_asof"].iloc[-1] == 184.0


def test_the_s_window_is_two_periods_not_four():
    out = _run(_REPEAT_S, "S")
    assert out["free_cash_flow_ttm_asof"].tolist() == [40.0, 80.0, 88.0, 104.0]
    assert out["revenue_ttm_asof"].tolist() == [100.0, 200.0, 220.0, 250.0]


def test_distinct_quarters_are_unaffected():
    out = _run(_DISTINCT_Q, "Q")
    assert out["free_cash_flow_ttm_asof"].tolist() == _expected_ttm(_DISTINCT_Q, 4)


def test_the_contract_refuses_the_transition_heuristic_body():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    The broken body is the pre-fix one: `_rolling_4q_ttm` at Q, which counts rows
    by value-change and scales up. It must be refused by `ensures`, not merely by
    a value assert.
    """

    def broken_body(frame, freq):
        out = compute_derived_variables(frame.copy(), freq=freq)
        out["free_cash_flow_ttm_asof"] = dv._rolling_4q_ttm(out["free_cash_flow"])
        return out

    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted the transition-heuristic TTM body")
