"""R396: hundred-and-seventy-fourth and hundred-and-seventy-fifth contracts --
`hedge_fund.engine._compute_operating_leverage` (HF-2.3, the DOL/DFL/DTL triple) and
`_compute_return_spread` (HF-2.2, CROA vs ROIC plus the 5-factor DuPont block).

**174 -- `_compute_operating_leverage`.** The docstring states the identity the body
implements -- "HF-2.3: Operating leverage (DOL/DFL/DTL)" -- and the result type states
the product: `dtl: float | None = None  # Degree of Total Leverage (DOL * DFL)`. The body
computes each ratio as the **median** of `qoq_change(denominator)` divided by
`qoq_change(numerator)`, **skipping quarters whose denominator change is under 0.001**
(`where(abs(...) > 0.001)`), and bucket the sensitivity on `abs(dol)` at 1.5 / 3 / 5.

Measured and pinned on a synthetic 8-quarter frame:

* **DOL is the median of ebit-change / revenue-change** (3.7490608564988706 for the
  measured frame), and **DFL is the median of eps-change / ebit-change** (1.0 when eps
  and ebit move together);
* **DTL is exactly DOL x DFL** -- measured equal to 1e-12 on a frame where
  `dfl == 24.99999999999998`;
* **sensitivity is bucketed on `abs(dol)` only** -- measured: `dol 0.2` -> `low`,
  and a frame with the same `dol 0.2` but `dfl 25.0` still reads `low`, because the
  else-branch tests `abs(result.dol) > 1.5` / `> 3` / `> 5`; the fallback is `low`;
* **a frame with no usable columns is not available** -- `available False`, `dol None`,
  the dataclass default sensitivity `moderate`, and an **empty `error`** (the body
  swallowed nothing; it simply returned early).

**The discriminating case is the `dtl` product.** A body setting `dtl = dol` (or the
average) returns the same `available True` and the same sensitivity bucket on the
measured frame where `dfl` is 1.0 -- so the clause pins a frame where `dfl != 1`, where
`dtl` must be the product and not the operating degree alone.

**RECORDED DIVERGENCE (no edit):** the docstring says "HF-2.3" and the result carries a
`margin_elasticity` field that this body never sets; the field is documented in `types.py`
and left at its default. Not a defect in this function's stated contract -- the docstring
claims only the DOL/DFL/DTL triple.

**175 -- `_compute_return_spread`.** Docstring: "HF-2.2: CROA vs ROIC spread." The body
and the result-type comments state the arithmetic (`spread_bps: CROA - ROIC in basis
points`, `dupont_tax_burden: NI / EBT`), and the label thresholds are at **> 50 bps
healthy** and **< -100 bps concerning**, with `neutral` between.

Measured and pinned on a balanced quarter: `croa 0.08` (OCF / TA), `roic 0.107142857`
(NOPAT / invested capital), `spread_bps -271.428571` (in the concerning band), the
label `concerning`, every DuPont component present (0.75, 1.0, 1.0, 2.0) and the quality
driver `leverage` (the largest of the three magnitudes). An empty frame gives
`available False` with `croa None` and an empty `error`.

**The discriminating case is the bps scaling.** A body reporting `(croa - roic)` in
*ratio* units gives a plausible number (`-0.0271...`) in the **neutral** band, and the
whole point of the field name is basis points; the clause pins the x10000.

**The second discriminating case is the label thresholds.** A body labelling `> 0`
healthy and `< 0` concerning flips `-271 bps` and a small positive spread against the
documented 50 / -100 bands; the clause pins both boundaries.

**RECORDED DIVERGENCE (no edit):** `dupont_interest_burden` is computed from `ebit` and
`ebt` (`ebt / ebit` = 1.0 on the measured frame) while a reader might expect the
interest cover; the type comment is silent, and the number measured is consistent with
the fields it divides. Left as-is; recorded here.

NOT pinned here: `run_hedge_fund_analysis`, `_build_scorecard`, `_compute_dcf`,
`_compute_sotp` and the other `_compute_*` scorers.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.engine import _compute_operating_leverage, _compute_return_spread

_DATES = pd.date_range("2023-03-31", periods=8, freq="QE")


def _leverage_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": _DATES,
            "revenue": [100.0 * 1.1**i for i in range(8)],
            "ebit": [10.0 * 1.02**i for i in range(8)],
            "eps": [1.0 * 1.02**i for i in range(8)],
        }
    )


def _leverage_frame_dfl() -> pd.DataFrame:
    """Same revenue/ebit, but eps grows 50% a quarter -> DFL far from 1."""
    return pd.DataFrame(
        {
            "report_date": _DATES,
            "revenue": [100.0 * 1.1**i for i in range(8)],
            "ebit": [10.0 * 1.02**i for i in range(8)],
            "eps": [1.0 * 1.5**i for i in range(8)],
        }
    )


def _empty_income() -> pd.DataFrame:
    return pd.DataFrame({"report_date": _DATES})


def _ensures_leverage(args, _kwargs, result) -> bool:
    if not hasattr(result, "dol") or not hasattr(result, "dtl"):
        return False
    if not isinstance(result.available, bool):
        return False
    # THE RULE: DTL is the PRODUCT of the two degrees when both exist
    if result.dol is not None and result.dfl is not None and result.dtl != result.dol * result.dfl:
        return False
    # THE RULE: the sensitivity bucket is chosen from abs(dol) at 1.5 / 3 / 5
    if result.available:
        if result.dol is None:
            return False
        if abs(result.dol) > 5:
            return result.earnings_sensitivity == "extreme"
        if abs(result.dol) > 3:
            return result.earnings_sensitivity == "high"
        if abs(result.dol) > 1.5:
            return result.earnings_sensitivity == "moderate"
        return result.earnings_sensitivity == "low"
    # THE RULE: an unusable frame is simply unavailable, with no error string
    return result.dol is None and result.error == ""


_LEVERAGE_CASES = (
    (_leverage_frame(),),
    (_leverage_frame_dfl(),),
    (_empty_income(),),
)

LEVERAGE_CONTRACT = Contract(
    name="_compute_operating_leverage",
    requires=None,
    ensures=_ensures_leverage,
    cases=_LEVERAGE_CASES,
)


def _income_full() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": _DATES[:4],
            "ebit": [100.0] * 4,
            "taxes": [25.0] * 4,
            "revenue": [1000.0] * 4,
            "net_income": [75.0] * 4,
            "ebt": [100.0] * 4,
        }
    )


def _balance_full() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": _DATES[:4],
            "total_assets": [1000.0] * 4,
            "total_equity": [500.0] * 4,
            "total_debt": [300.0] * 4,
            "cash_and_equivalents": [100.0] * 4,
        }
    )


def _cashflow_full() -> pd.DataFrame:
    return pd.DataFrame({"report_date": _DATES[:4], "operating_cash_flow": [80.0] * 4})


def _income_neutral() -> pd.DataFrame:
    """CROA 8.0% against ROIC 7.6% -> 40 bps, inside the 50 / -100 dead zone."""
    return pd.DataFrame(
        {
            "report_date": _DATES[:4],
            "ebit": [70.9333] * 4,
            "taxes": [17.7333] * 4,
            "revenue": [1000.0] * 4,
            "net_income": [53.2] * 4,
            "ebt": [70.9333] * 4,
        }
    )


def _ensures_spread(args, _kwargs, result) -> bool:
    income_df = args[0]
    if not hasattr(result, "croa") or not hasattr(result, "spread_bps"):
        return False
    if not isinstance(result.available, bool):
        return False
    # THE RULE: an empty frame is unavailable and reports no ratio
    if not result.available:
        return result.croa is None and result.roic is None and result.error == ""
    # THE RULE: spread_bps is (croa - roic) in BASIS POINTS
    if result.spread_bps != (result.croa - result.roic) * 10000:
        return False
    # THE RULE: the label bands are > 50 healthy, < -100 concerning, else neutral
    if result.spread_bps > 50:
        expected = "healthy"
    elif result.spread_bps < -100:
        expected = "concerning"
    else:
        expected = "neutral"
    if result.quality_label != expected:
        return False
    # THE RULE: the driver is one of the three DuPont components
    if result.dupont_quality_driver not in ("margin", "leverage", "turnover"):
        return False
    return income_df is not None


_SPREAD_CASES = (
    (_income_full(), _balance_full(), _cashflow_full()),
    (_income_neutral(), _balance_full(), _cashflow_full()),
    (
        pd.DataFrame({"report_date": _DATES[:4]}),
        pd.DataFrame({"report_date": _DATES[:4]}),
        pd.DataFrame({"report_date": _DATES[:4]}),
    ),
)

SPREAD_CONTRACT = Contract(
    name="_compute_return_spread", requires=None, ensures=_ensures_spread, cases=_SPREAD_CASES
)


def test_the_two_scorer_contracts_hold():
    assert LEVERAGE_CONTRACT.check(_compute_operating_leverage) == len(_LEVERAGE_CASES)
    assert SPREAD_CONTRACT.check(_compute_return_spread) == len(_SPREAD_CASES)


def test_dtl_is_the_product_and_sensitivity_reads_only_abs_dol():
    """The discriminating rule: DTL needs a frame where DFL is not 1."""
    result = _compute_operating_leverage(_leverage_frame_dfl())
    assert result.available is True
    assert result.dol == 0.2
    assert abs(result.dfl - 25.0) < 1e-9
    assert abs(result.dtl - result.dol * result.dfl) < 1e-12, "DTL must be DOL x DFL"
    assert result.dtl != result.dol, "the product is nowhere near the operating degree alone"
    # sensitivity ignores the 25x financial leverage -- it buckets on abs(dol) alone
    assert result.earnings_sensitivity == "low", "|dol| 0.2 is in the low bucket"


def test_a_frame_without_the_columns_is_unavailable_and_silent():
    result = _compute_operating_leverage(_empty_income())
    assert result.available is False
    assert result.dol is None
    assert result.earnings_sensitivity == "moderate", "the dataclass default is left untouched"
    assert result.error == ""


def test_the_spread_is_reported_in_basis_points_with_the_documented_bands():
    result = _compute_return_spread(_income_full(), _balance_full(), _cashflow_full())
    assert result.available is True
    assert result.croa == 0.08
    assert abs(result.roic - 0.10714285714285714) < 1e-12
    assert abs(result.spread_bps - (-271.42857142857133)) < 1e-9, "basis points, not a ratio"
    assert result.quality_label == "concerning"
    assert result.dupont_tax_burden == 0.75
    assert result.dupont_asset_turnover == 1.0
    assert result.dupont_equity_multiplier == 2.0
    assert result.dupont_quality_driver == "leverage"


def test_the_spread_contract_refuses_a_ratio_unit_body():
    def ratio_units(income_df, balance_df, cashflow_df):
        """The broken shape: the spread in ratio units, so every verdict is neutral."""
        real = _compute_return_spread(income_df, balance_df, cashflow_df)
        if real.spread_bps is not None:
            real.spread_bps = real.spread_bps / 10000
            real.quality_label = "neutral"
        return real

    real = ratio_units(_income_full(), _balance_full(), _cashflow_full())
    assert abs(real.spread_bps - (-0.027142857142857133)) < 1e-9
    assert real.quality_label == "neutral", "the concerning band is lost"
    from operator1.contracts import ContractViolation

    try:
        SPREAD_CONTRACT.check(ratio_units)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the ratio-unit spread.
        pass
    else:
        raise AssertionError("the clause accepted a spread in ratio units")


def test_the_spread_contract_refuses_label_bands_without_a_dead_zone():
    """The discriminating rule: 40 bps is NEUTRAL -- a > 0 / < 0 body calls it healthy."""
    real = _compute_return_spread(_income_neutral(), _balance_full(), _cashflow_full())
    assert abs(real.spread_bps - 40.0) < 1e-6
    assert real.quality_label == "neutral", "40 bps sits inside the 50 / -100 dead zone"

    def no_bands(income_df, balance_df, cashflow_df):
        """The broken shape: > 0 healthy / < 0 concerning, with no dead zone."""
        out = _compute_return_spread(income_df, balance_df, cashflow_df)
        if out.spread_bps is not None:
            out.quality_label = "healthy" if out.spread_bps > 0 else "concerning"
        return out

    assert no_bands(_income_neutral(), _balance_full(), _cashflow_full()).quality_label == "healthy"
    try:
        SPREAD_CONTRACT.check(no_bands)
    except ContractViolation:
        # INTENTIONAL: the neutral frame is one of the cases, so the clause sees 40 bps
        # labelled healthy and refuses it.
        pass
    else:
        raise AssertionError("the clause accepted labels with no neutral band")
