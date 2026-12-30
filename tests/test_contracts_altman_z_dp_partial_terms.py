"""R517: three-hundred-and-tenth contract -- `operator1.hedge_fund.advanced_methods.
compute_altman_z_double_prime`, the Altman (2005) Z'' score.

**DEFECT FOUND AND FIXED (R517): a partial-term score was scaled up to stand in
for the missing terms, turning a DISTRESS reading into a "grey" one.**

Z'' is a four-term score with published coefficients and published thresholds::

    Z'' = 6.56*(WC/TA) + 3.26*(RE/TA) + 6.72*(EBIT/TA) + 1.05*(BV_Equity/TL)
    Z'' > 2.60 safe   |   Z'' < 1.10 distress   |   between: grey

The code counted how many of the four terms it could build and then, when fewer
than four were available, did::

    z = z / n_terms * 4

which INVENTS the missing terms at the average of the ones present. Measured
with only EBIT/TA available (EBIT 50, TA 1000):

| | value | zone |
|---|---|---|
| true partial z = 6.72 * 0.05 | **0.336** | below 1.10 -> distress |
| old scaling 0.336 / 1 * 4 | **1.344** | reported `grey (1/4 terms)` |

The thresholds 2.60/1.10 are calibrated for the FULL four-term score, so a
partial sum is not comparable to them and no zone may be claimed. Fixed: a
partial score is returned unscaled with the zone `partial (n/4 terms)`; the
thresholds are applied only when all four terms are present.

Pinned (clause 24 / Rattle): `requires` states both frames carry `total_assets`;
`ensures` states the RULE -- the value equals the sum of the terms that could be
built (no scaling), and a zone is claimed only for a full 4-term score. The case
table includes the 1-of-4 frame that discriminates; the last test substitutes the
pre-fix `z / n_terms * 4` body and REQUIRES THE CLAUSE to refuse it.

NOT pinned here: the coefficient values themselves (they match Altman 2005) and
the `safe_divide` zero-default.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.advanced_methods import compute_altman_z_double_prime

_COEF = {"WC/TA": 6.56, "RE/TA": 3.26, "EBIT/TA": 6.72, "BV/TL": 1.05}

_BAL_FULL = pd.DataFrame(
    {
        "total_assets": [1000.0],
        "current_assets": [300.0],
        "current_liabilities": [200.0],
        "retained_earnings": [100.0],
        "total_equity": [400.0],
        "total_liabilities": [600.0],
    }
)
_INC = pd.DataFrame({"ebit": [50.0]})
# only total_assets: the single-term frame that discriminates
_BAL_TA_ONLY = pd.DataFrame({"total_assets": [1000.0]})
# three of four terms (no equity)
_BAL_3 = _BAL_FULL.drop(columns=["total_equity"])


def _expected_terms(balance: pd.DataFrame) -> dict[str, float]:
    """The RULE: which terms exist, and their contribution."""
    ta = float(balance["total_assets"].iloc[-1])
    terms: dict[str, float] = {}
    if "current_assets" in balance.columns and "current_liabilities" in balance.columns:
        wc = float(balance["current_assets"].iloc[-1]) - float(
            balance["current_liabilities"].iloc[-1]
        )
        terms["WC/TA"] = _COEF["WC/TA"] * (wc / ta)
    if "retained_earnings" in balance.columns:
        terms["RE/TA"] = _COEF["RE/TA"] * (float(balance["retained_earnings"].iloc[-1]) / ta)
    if "ebit" in _INC.columns:
        terms["EBIT/TA"] = _COEF["EBIT/TA"] * (float(_INC["ebit"].iloc[-1]) / ta)
    if "total_equity" in balance.columns and "total_liabilities" in balance.columns:
        tl = float(balance["total_liabilities"].iloc[-1])
        if tl > 0:
            terms["BV/TL"] = _COEF["BV/TL"] * (float(balance["total_equity"].iloc[-1]) / tl)
    return terms


def _requires(income_df, balance_df) -> bool:
    return "total_assets" in balance_df.columns and float(balance_df["total_assets"].iloc[-1]) > 0


def _ensures(args, _kwargs, result) -> bool:
    """The RULE, not a shape.

    * the score equals the sum of the terms that COULD be built -- never scaled
      up to stand in for missing terms;
    * a zone is claimed only when all four terms exist (safe / grey / distress);
      otherwise the zone says it is partial.
    """
    balance = args[1]
    value, zone = result
    if value is None:
        return True
    terms = _expected_terms(balance)
    n = len(terms)
    if abs(value - sum(terms.values())) > 1e-6:
        return False
    if n == 4:
        return zone in ("safe", "grey", "distress")
    return zone == f"partial ({n}/4 terms)"


_CONTRACT = Contract(
    name="compute_altman_z_double_prime",
    requires=_requires,
    ensures=_ensures,
    cases=((_INC, _BAL_FULL), (_INC, _BAL_3), (_INC, _BAL_TA_ONLY)),
)


def test_the_contract_holds():
    assert _CONTRACT.check(compute_altman_z_double_prime) == 3


def test_a_single_term_is_not_scaled_up():
    """The discriminator: pre-fix this was (1.344, 'grey (1/4 terms)')."""
    value, zone = compute_altman_z_double_prime(_INC, _BAL_TA_ONLY)
    assert abs(value - 0.336) < 1e-6
    assert zone == "partial (1/4 terms)"


def test_a_partial_score_claims_no_zone():
    for bal in (_BAL_3, _BAL_TA_ONLY):
        _value, zone = compute_altman_z_double_prime(_INC, bal)
        assert zone.startswith("partial")
        assert "safe" not in zone and "distress" not in zone and "grey" not in zone


def test_the_full_four_term_score_still_gets_a_zone():
    value, zone = compute_altman_z_double_prime(_INC, _BAL_FULL)
    assert zone in ("safe", "grey", "distress")
    assert abs(value - 2.018) < 1e-3


def test_a_frame_without_total_assets_returns_none():
    """No total_assets -> the guard returns (None, ""); it must not raise."""
    value, zone = compute_altman_z_double_prime(_INC, _BAL_TA_ONLY.drop(columns=["total_assets"]))
    assert value is None
    assert zone == ""


def test_the_contract_refuses_the_scale_up_body():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it."""

    def broken_body(income_df, balance_df):
        value, zone = compute_altman_z_double_prime(income_df, balance_df)
        terms = _expected_terms(balance_df)
        if len(terms) < 4 and value is not None:
            value = value / len(terms) * 4  # the pre-fix scale-up
            zone = "grey"
        return value, zone

    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted the scaled-up partial score")
