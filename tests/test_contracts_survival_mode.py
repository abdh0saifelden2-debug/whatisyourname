"""R318: eighty-third contract -- `compute_company_survival_flag`, its frequency gates
and the cash-adequacy floor.

The module docstring states the trigger list ("company_survival_mode_flag: triggered when
ANY of the following are true for a given day t: current_ratio < 1.0, debt_to_equity_abs
> 3.0, fcf_yield < 0, drawdown_252d < -0.40, conflict_intensity_score > 0.7,
sanctions_flag == 1"), and the function docstring adds the reason the gates exist:
"At D/W/M, the ``fcf_yield`` trigger is skipped because flow-variable interpolation
produces a distorted value (~0.04% instead of ~3.3%)".

Measured and pinned (every case run against the real function):

* the flag is an **integer series named `company_survival_mode_flag`**, the same length
  and index as the input;
* a **missing column is never a trigger** -- a frame with none of the trigger columns
  returns all zeros with the documented warning, it does not raise;
* **NaN is not a trigger**: `current_ratio = NaN` gives 0, so a missing fundamental
  cannot fire a distress flag (measured `[0, 0, 0]`);
* the **frequency gates**, which is the discriminating half:
    - `fcf_yield` fires at Q/A/S and is SILENT at D/W (measured `[1,0,0]` vs `[0,0,0]`);
    - `inst_flow_momentum` fires at D/W and is SILENT at Q/A/S;
    - `gross_margin` fires at Q/S and NOT at A;
    - `revenue_growth_yoy` and `fh_altman_z_score` are Q/A/S-only;
* the thresholds are **strict** on both sides of each boundary (`3.01` fires, `3.00`
  does not; `-0.41` fires, `-0.40` does not);
* the **cash-adequacy floor suppresses liquidity triggers only**: with `$20B` cash
  against a `$1T` cap, `current_ratio < 1.0` stops firing while a `-60%` drawdown still
  does (measured `[0, 1, 0]`), and removing the cash columns restores `[1, 1, 1]`.

NOT pinned here: the sector override block (`survival_thresholds.sector_overrides`),
which reads config and is pinned by `tests/test_scoring_weights.py`. No case passes a
`sector` string, so that block is inert in this table.

The falsification body that matters is the frequency gate: a body ignoring `freq` still
satisfies "a 0/1 series of the right length" and silently fires the distorted
interpolated `fcf_yield` on daily data.
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_mode import compute_company_survival_flag
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=3, freq="D")


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_flag(args, kwargs, result) -> bool:
    df = args[0]
    if not isinstance(result, pd.Series):
        return False
    if result.name != "company_survival_mode_flag":
        return False
    if len(result) != len(df):
        return False
    if not result.index.equals(df.index):
        return False
    # 0/1 only: the flag is a boolean published as an integer
    if not set(result.unique()) <= {0, 1}:
        return False
    # THE GATE RULE, stated in the clause so a body that ignores `freq` is refused:
    # a frame whose ONLY trigger column is fcf_yield cannot fire at D/W (the
    # interpolated flow ratio is distorted there), and one whose only trigger is
    # inst_flow_momentum cannot fire at Q/A/S (that column is daily-only).
    cols = set(df.columns)
    freq = (kwargs.get("freq") or "D").upper()
    if cols == {"fcf_yield"} and freq in {"D", "W"}:
        return bool((result == 0).all())
    if cols == {"inst_flow_momentum"} and freq in {"Q", "A", "S"}:
        return bool((result == 0).all())
    return True


_CASES = (
    # no trigger column at all
    (_frame(close=[1.0, 2.0, 3.0]),),
    # the universal triggers
    (_frame(current_ratio=[0.99, 1.0, 1.01]),),
    (_frame(debt_to_equity_abs=[3.01, 3.0, 2.99]),),
    (_frame(drawdown_252d=[-0.41, -0.40, -0.39]),),
    # NaN must not fire
    (_frame(current_ratio=[float("nan")] * 3),),
    # the frequency gates
    (_frame(fcf_yield=[-0.1, 0.1, 0.0]), {"freq": "Q"}),
    (_frame(fcf_yield=[-0.1, 0.1, 0.0]), {"freq": "D"}),
    (_frame(inst_flow_momentum=[-0.16, -0.15, -0.14]), {"freq": "D"}),
    (_frame(inst_flow_momentum=[-0.16, -0.15, -0.14]), {"freq": "Q"}),
    (_frame(gross_margin=[-0.01, 0.0, 0.01]), {"freq": "Q"}),
    (_frame(gross_margin=[-0.01, 0.0, 0.01]), {"freq": "A"}),
    # the cash-adequacy floor
    (
        _frame(
            current_ratio=[0.5, 0.5, 0.5],
            drawdown_252d=[-0.1, -0.6, -0.1],
            cash_and_equivalents=[2e10] * 3,
            market_cap=[1e12] * 3,
        ),
    ),
)

FLAG_CONTRACT = Contract(
    name="compute_company_survival_flag",
    requires=None,
    ensures=_ensures_flag,
    cases=_CASES,
)


def test_the_flag_contract_holds():
    assert FLAG_CONTRACT.check(compute_company_survival_flag) == len(_CASES)


def test_the_flag_is_an_integer_series_with_the_published_name():
    got = compute_company_survival_flag(_frame(current_ratio=[0.99, 1.0, 1.01]))
    assert got.name == "company_survival_mode_flag"
    assert list(got) == [1, 0, 0]
    assert got.dtype.kind == "i"


def test_a_frame_with_no_trigger_column_returns_zeros_not_an_error():
    got = compute_company_survival_flag(_frame(close=[1.0, 2.0, 3.0]))
    assert list(got) == [0, 0, 0]


def test_nan_never_fires_a_trigger():
    got = compute_company_survival_flag(_frame(current_ratio=[float("nan")] * 3))
    assert list(got) == [0, 0, 0], "a NaN fundamental fired the survival flag"


def test_the_thresholds_are_strict_on_both_sides():
    assert list(compute_company_survival_flag(_frame(debt_to_equity_abs=[3.01, 3.0, 2.99]))) == [
        1,
        0,
        0,
    ]
    assert list(compute_company_survival_flag(_frame(drawdown_252d=[-0.41, -0.40, -0.39]))) == [
        1,
        0,
        0,
    ]


def test_fcf_yield_fires_only_at_the_native_ratio_frequencies():
    """The documented gate: flow/market ratios are distorted at D/W by interpolation."""
    frame = _frame(fcf_yield=[-0.1, 0.1, 0.0])
    for freq in ("Q", "A", "S"):
        assert list(compute_company_survival_flag(frame, freq=freq)) == [1, 0, 0], freq
    for freq in ("D", "W"):
        assert list(compute_company_survival_flag(frame, freq=freq)) == [0, 0, 0], freq


def test_institutional_flow_fires_only_at_the_daily_frequencies():
    frame = _frame(inst_flow_momentum=[-0.16, -0.15, -0.14])
    for freq in ("D", "W"):
        assert list(compute_company_survival_flag(frame, freq=freq)) == [1, 0, 0], freq
    for freq in ("Q", "A", "S"):
        assert list(compute_company_survival_flag(frame, freq=freq)) == [0, 0, 0], freq


def test_gross_margin_is_quarter_and_semi_only():
    """The code gates gross_margin on `freq in ("Q", "S")` -- A is excluded."""
    frame = _frame(gross_margin=[-0.01, 0.0, 0.01])
    assert list(compute_company_survival_flag(frame, freq="Q")) == [1, 0, 0]
    assert list(compute_company_survival_flag(frame, freq="S")) == [1, 0, 0]
    assert list(compute_company_survival_flag(frame, freq="A")) == [0, 0, 0]


def test_the_two_frequency_sets_are_qas_and_dw_which_the_design_matrix_disagrees_with():
    """RECORDED DIVERGENCE (R318), pinned so a change is deliberate.

    `plans/per-frequency-survival-criteria-design.md`'s Summary Matrix puts W with M
    (4 triggers, no institutional data): "inst_flow_momentum ... W: N". The code gates
    those columns on `_daily_freqs = {"D", "W"}`, so a weekly frame that carries
    `inst_flow_momentum` / `merton_dd` / `vol_of_vol_21d` DOES fire them (measured
    1 at both D and W for all three). The gate is column-driven, and the module
    docstring only documents the fcf_yield side ("At D/W/M, the fcf_yield trigger is
    skipped"), so neither side of this disagreement is a typo -- one of the two
    documents is wrong.

    Left as-is on purpose: narrowing the gate changes published weekly survival flags
    (rules 6-8), which is an owner decision, not a contract's.
    """
    daily_only = {
        "inst_flow_momentum": [-0.16, -0.15, -0.14],
        "merton_dd": [0.5, 1.0, 2.0],
        "vol_of_vol_21d": [9.0, 0.0, 0.0],
    }
    for column, values in daily_only.items():
        frame = _frame(**{column: values})
        at_d = list(compute_company_survival_flag(frame, freq="D"))
        at_w = list(compute_company_survival_flag(frame, freq="W"))
        assert at_d == [1, 0, 0], (column, at_d)
        assert at_w == at_d, (
            f"{column}: W no longer matches D -- if this was the design-matrix fix, "
            "update this test and the ledger row R318"
        )
        for freq in ("M", "Q", "S", "A"):
            assert list(compute_company_survival_flag(frame, freq=freq)) == [0, 0, 0], (
                column,
                freq,
            )


def test_the_cash_floor_suppresses_liquidity_but_never_non_liquidity_triggers():
    """$20B cash / $1T cap is 'adequate'; a -60% drawdown is still real distress."""
    frame = _frame(
        current_ratio=[0.5, 0.5, 0.5],
        drawdown_252d=[-0.1, -0.6, -0.1],
        cash_and_equivalents=[2e10] * 3,
        market_cap=[1e12] * 3,
    )
    assert list(compute_company_survival_flag(frame)) == [0, 1, 0]
    without_cash = frame.drop(columns=["cash_and_equivalents", "market_cap"])
    assert list(compute_company_survival_flag(without_cash)) == [1, 1, 1]


def test_the_contract_refuses_a_body_that_ignores_the_frequency_gate():
    def ignores_freq(df: pd.DataFrame, thresholds=None, freq: str = "D", sector: str = ""):
        """Answers every frequency from the Q/A/S path: fires the distorted fcf_yield."""
        return compute_company_survival_flag(df, thresholds, freq="Q", sector=sector)

    frame = _frame(fcf_yield=[-0.1, 0.1, 0.0])
    try:
        FLAG_CONTRACT.check(ignores_freq)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the body; a caught violation is the pass.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the frequency gate")
    # and the rule itself, stated directly
    assert list(compute_company_survival_flag(frame, freq="D")) == [0, 0, 0]
    assert not _ensures_flag(
        (frame,), {"freq": "D"}, compute_company_survival_flag(frame, freq="Q")
    ), "the clause accepted the Q-path answer for a D frame"
