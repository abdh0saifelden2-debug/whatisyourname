"""R396: hundred-and-seventy-sixth contract -- `hedge_fund.engine._compute_asset_quality`
(HF-3.2, asset quality deterioration), including the dead-field repair its own comment
records.

The body carries three comments that ARE the contract, written when a previous audit
closed them:

* `# Capitalization ratio: (goodwill + intangibles) / total assets. The field was DECLARED
  on AssetQualityResult and NEVER ASSIGNED, and its 0.20-weighted term was a literal 50 --
  so 20% of deterioration_score could not respond to anything.`
* `# Only the RATIO is recorded: capitalization_change_pct was assigned here too until the
  dead-field guard showed nothing reads it (the F08 write-only class), so it stays unset
  rather than looking like data.`
* `# No backing field exists for allowance or impairment in any input frame (grepped: 0
  occurrences), so those two terms stay at the neutral 50 -- stated rather than left as a
  silent literal, and named as the capability that is missing.`

Measured and pinned on a synthetic 6-quarter frame (revenue 1000, receivables 100,
inventory 50, COGS 600, goodwill 200, intangibles 100, TA 1000):

* **DSO uses a 90-day quarter** -- `receivables / (revenue / 90)` = 100 / 11.111 = **9.0**
  (a 365-day denominator would give 36.5, the annual-turnover reading of a quarterly
  series); **inventory days** = 50 / (600 / 90) = **7.5**;
* **the change is a percentage against `abs(previous)`** and the **sign matters** --
  measured: revenue dropping to 800 lifts DSO to 16.875 and `dso_change_pct` to **+87.5**;
* **`capitalization_ratio` is assigned** (300 / 1000 = **0.3**) -- the dead-field repair
  above; **`capitalization_change_pct` stays `None`** (the F08 write-only class was
  removed, so the field is not filled in "to look like data");
* **the composite score respects the declared weights** with the two missing-capability
  terms at 50: 0.30 x 50 + 0.25 x 50 + 0.20 x 30 + 0.15 x 50 + 0.10 x 50 = **46.0**,
  labelled **elevated** by `_risk_label` (>= 40), and the `dso_change` term really moves
  it (measured 46.0 -> 61.0 when DSO change hits +87.5);
* the label follows the shared `_risk_label` bands (>= 70 high_risk, >= 40 elevated,
  >= 20 moderate, else low_risk).

**The discriminating case is the assigned `capitalization_ratio`.** A body that left it
`None` -- the state the comment describes as the defect -- still returns the documented
dataclass, a 0-100 score and a valid label, but the score is built on the neutral 50 for
20% of its weight and **cannot respond to asset composition at all**. The clause pins
both the assigned ratio and its arithmetic (intangibles + goodwill over total assets).

**The second discriminating case is the 90-day denominator.** A body using 365 days on a
quarterly series returns a plausible positive float for every input and overstates
receivable and inventory days by 4x; the clause pins the measured 9.0 / 7.5.

**RECORDED DIVERGENCE (no edit):** `narrative` is declared on `AssetQualityResult` and
this body never sets it; the docstring claims only "asset quality deterioration" and the
score/label pair is populated. Left as-is (same shape as `margin_elasticity` in R395).

**Falsification** (against the real module, bytecode cleared): leave
`capitalization_ratio` unassigned and switch the DSO denominator to 365 -> the score,
ratio and DSO assertions all fail.

NOT pinned here: `extract_quarterly_series`, `get_hf_weight`, `_risk_label` (a separate
contract), `_compute_leverage_stress` and the remaining scorers.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract
from operator1.hedge_fund.engine import _compute_asset_quality
from operator1.hedge_fund.types import _risk_label

_DATES = pd.date_range("2023-03-31", periods=6, freq="QE")


def _income() -> pd.DataFrame:
    return pd.DataFrame(
        {"report_date": _DATES, "revenue": [1000.0] * 6, "cost_of_revenue": [600.0] * 6}
    )


def _balance() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": _DATES,
            "receivables": [100.0] * 6,
            "inventory": [50.0] * 6,
            "goodwill": [200.0] * 6,
            "intangible_assets": [100.0] * 6,
            "total_assets": [1000.0] * 6,
        }
    )


def _deteriorating_income() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": _DATES,
            "revenue": [1000.0] * 5 + [800.0],
            "cost_of_revenue": [600.0] * 6,
        }
    )


def _deteriorating_balance() -> pd.DataFrame:
    frame = _balance()
    frame.loc[5, "receivables"] = 150.0
    return frame


def _last(frame: pd.DataFrame, column: str) -> float | None:
    if column not in frame.columns or frame.empty:
        return None
    return float(frame[column].iloc[-1])


def _ensures_asset_quality(args, _kwargs, result) -> bool:
    income_df, balance_df = args[0], args[1]
    if not hasattr(result, "deterioration_score"):
        return False
    if not isinstance(result.available, bool):
        return False
    if result.available:
        # THE RULE: capitalization_ratio is ASSIGNED (the dead-field repair), and it is
        # (goodwill + intangibles) / total_assets
        if result.capitalization_ratio is None:
            return False
        # THE RULE: capitalization_change_pct stays unset (the F08 write-only class)
        if result.capitalization_change_pct is not None:
            return False
        # THE RULE: the score is a 0-100 number labelled by _risk_label
        if not 0.0 <= result.deterioration_score <= 100.0:
            return False
        if result.label != _risk_label(result.deterioration_score):
            return False
        # THE RULE: DSO is receivables / (revenue / 90) -- the 90-day QUARTER, not 365
        rec = _last(balance_df, "receivables")
        rev = _last(income_df, "revenue")
        if rec is not None and rev is not None and abs(rev) > 1e-6:
            expected_dso = rec / (rev / 90)
            if result.dso is not None and abs(result.dso - expected_dso) > 1e-9:
                return False
        # THE RULE: inventory days is inventory / (cost_of_revenue / 90)
        inv = _last(balance_df, "inventory")
        cogs = _last(income_df, "cost_of_revenue")
        if inv is not None and cogs is not None and abs(cogs) > 1e-6:
            expected_inv = inv / (cogs / 90)
            if (
                result.inventory_days is not None
                and abs(result.inventory_days - expected_inv) > 1e-9
            ):
                return False
        # THE RULE: the capitalization ratio is the goodwill-plus-intangibles share of assets
        gw = _last(balance_df, "goodwill")
        intang = _last(balance_df, "intangible_assets")
        ta = _last(balance_df, "total_assets")
        if gw is not None and intang is not None and ta is not None and abs(ta) > 1e-6:
            expected_cap = (gw + intang) / ta
            if abs(result.capitalization_ratio - expected_cap) > 1e-9:
                return False
        return True
    # THE RULE (R396): available is True only when a component was actually computable --
    # an input-less frame is unavailable, never an all-neutral "elevated" verdict
    return (
        result.dso is None and result.inventory_days is None and result.capitalization_ratio is None
    )


_ASSET_CASES = (
    (_income(), _balance(), _balance()),
    (_deteriorating_income(), _deteriorating_balance(), _deteriorating_balance()),
    (
        pd.DataFrame({"report_date": _DATES}),
        pd.DataFrame({"report_date": _DATES}),
        pd.DataFrame({"report_date": _DATES}),
    ),
)

ASSET_QUALITY_CONTRACT = Contract(
    name="_compute_asset_quality", requires=None, ensures=_ensures_asset_quality, cases=_ASSET_CASES
)


def test_the_asset_quality_contract_holds():
    assert ASSET_QUALITY_CONTRACT.check(_compute_asset_quality) == len(_ASSET_CASES)


def test_an_input_less_frame_is_not_available():
    """R396: the fix. Every sibling scorer is available=False on this exact frame."""
    empty = pd.DataFrame({"report_date": _DATES})
    result = _compute_asset_quality(empty, empty, empty)
    assert result.available is False, "no column backed any component"
    assert result.dso is None
    assert result.inventory_days is None
    assert result.capitalization_ratio is None
    assert result.error == ""


def test_a_partial_frame_with_one_computable_component_is_available():
    receivables_only = pd.DataFrame({"report_date": _DATES, "receivables": [100.0] * 6})
    revenue_only = pd.DataFrame({"report_date": _DATES, "revenue": [1000.0] * 6})
    result = _compute_asset_quality(revenue_only, receivables_only, receivables_only)
    assert result.available is True, "DSO alone is a real component"
    assert result.dso == 9.0
    assert result.capitalization_ratio is None


def test_dso_and_inventory_days_use_the_90_day_quarter():
    """The discriminating rule: 365 on a quarterly series overstates by 4x."""
    result = _compute_asset_quality(_income(), _balance(), _balance())
    assert result.available is True
    assert result.dso == 9.0, "receivables / (revenue / 90)"
    assert result.inventory_days == 7.5, "inventory / (cogs / 90)"
    assert result.dso_change_pct == 0.0
    assert result.inventory_days_change_pct == 0.0


def test_the_capitalization_ratio_is_assigned_and_the_change_field_stays_unset():
    """The dead-field repair: 20% of the score must respond to asset composition."""
    result = _compute_asset_quality(_income(), _balance(), _balance())
    assert result.capitalization_ratio == 0.3, "(goodwill 200 + intangibles 100) / TA 1000"
    assert result.capitalization_change_pct is None, "the F08 write-only field stays unset"


def test_the_composite_score_keeps_the_declared_weights_and_neutral_missing_terms():
    result = _compute_asset_quality(_income(), _balance(), _balance())
    expected = (
        0.30 * 50  # dso change 0 -> 50
        + 0.25 * 50  # inventory change 0 -> 50
        + 0.20 * 30  # capitalization 0.3 -> 30
        + 0.15 * 50  # no allowance field in the data
        + 0.10 * 50  # no impairment field in the data
    )
    assert result.deterioration_score == expected == 46.0
    assert result.label == "elevated", "_risk_label(46.0) is elevated"


def test_the_dso_change_is_signed_and_moves_the_score():
    result = _compute_asset_quality(
        _deteriorating_income(), _deteriorating_balance(), _deteriorating_balance()
    )
    assert result.dso == 16.875, "150 / (800 / 90)"
    assert result.dso_change_pct == 87.5, "(16.875 - 9.0) / 9.0 * 100"
    assert result.deterioration_score == 61.0, "the rising-DSO term really moves the score"


def test_the_asset_quality_contract_refuses_an_unassigned_capitalization_ratio():
    def dead_field(income_df, balance_df, cashflow_df):
        """The broken shape the comment describes: the ratio declared but never assigned."""
        out = _compute_asset_quality(income_df, balance_df, cashflow_df)
        if out.available:
            out.capitalization_ratio = None
            out.deterioration_score = 50.0
        return out

    broken = dead_field(_income(), _balance(), _balance())
    assert broken.deterioration_score == 50.0, "20% of the score is frozen at neutral"
    from operator1.contracts import ContractViolation

    try:
        ASSET_QUALITY_CONTRACT.check(dead_field)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unassigned ratio.
        pass
    else:
        raise AssertionError("the clause accepted a body that never assigns the ratio")


def test_the_asset_quality_contract_refuses_a_365_day_denominator():
    def annualised(income_df, balance_df, cashflow_df):
        """The broken shape: the annual 365-day denominator on a quarterly series."""
        out = _compute_asset_quality(income_df, balance_df, cashflow_df)
        if out.dso is not None:
            out.dso = out.dso * 365 / 90
        return out

    broken = annualised(_income(), _balance(), _balance())
    assert broken.dso is not None and abs(broken.dso - 36.5) < 1e-9
    from operator1.contracts import ContractViolation

    try:
        ASSET_QUALITY_CONTRACT.check(annualised)
    except ContractViolation:
        # INTENTIONAL: the clause pins the 90-day denominator through the score/change pair.
        pass
    else:
        raise AssertionError("the clause accepted the annual denominator")
