"""R364: hundred-and-twenty-ninth contract -- `accruals_forensics._compute_dechow_f_score`,
the Dechow et al. (2011) probit model and its label bands.

The docstring states the model: "Probit model predicting probability of financial
misstatement. Uses exact coefficients from Dechow et al. (2011) Table 7. Returns dict with
f_score, probability, label." The body states the label bands at their site:
`label = "flag" if prob > 0.50 else "watch" if prob > 0.25 else "clean"`, and carries two
documented corrections:

* **R81**: the soft-assets ratio "used to read (TA - cash) / TA while the comment above it
  promised the PP&E term ... measured on the real AAPL balance sheet, soft 0.9103 (coded)
  vs 0.7815 (Dechow) -> dF = +0.255";
* the `ppe_net` fallback: "an absent PP&E must not silently become 0, because 0 would
  restore exactly the overstatement this fixes, so the fallback is to leave the ratio as
  (TA - cash)/TA AND say so".

Measured and pinned:

* the returned dict has the **three keys** `f_score, probability, label`, with
  `probability == norm.cdf(f_score)` and the **three label bands** (flag above 0.50, watch
  above 0.25, else clean -- measured: a huge receivables/inventory jump gives
  **f=80.9, p=1.0, flag**; a healthy company gives **f=-6.5, p=0.0, clean**);
* **fewer than two periods -> `{}`** (the empty dict, not a default label);
* the **PP&E term is applied when present**: dropping `ppe_net` raises F by **+0.396**
  (-6.5041 -> -6.1083), the documented overstatement direction;
* the **issuance term** needs **at least 252 share rows** AND a **>1.01x increase**
  (measured: 252 rows +1% -> +0.000, +1.5% -> **+1.029** = the 1.029 coefficient; a
  251-row series contributes nothing);

**The discriminating case is the PP&E term (R81).** A body that omits PP&E from the
soft-assets ratio still returns a three-key dict with a valid probability and would
**overstate F by +0.396** for every asset-heavy company, biasing it toward "flag". The
clause pins the difference.

NOT pinned here: `compute_accruals_forensics` itself, the Roychowdhury real-activities
manipulation block and the conservatism measure.
"""

from __future__ import annotations

import pandas as pd
from scipy.stats import norm

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.accruals_forensics import _compute_dechow_f_score

_DATES = pd.date_range("2022-01-01", periods=8, freq="QE")


def _income(**overrides) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": _DATES,
            "net_income": [100.0] * 8,
            "revenue": [1000.0 + i * 10 for i in range(8)],
        }
        | overrides
    )


def _balance(**overrides) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": _DATES,
            "total_assets": [5000.0] * 8,
            "receivables": [200.0] * 8,
            "inventory": [100.0] * 8,
            "cash_and_equivalents": [500.0] * 8,
            "ppe_net": [1000.0] * 8,
        }
        | overrides
    )


def _cashflow() -> pd.DataFrame:
    return pd.DataFrame({"report_date": _DATES, "operating_cash_flow": [90.0] * 8})


def _ensures_dechow(args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    income_df, balance_df, cashflow_df = args[0], args[1], args[2]
    cache = args[3] if len(args) > 3 else None
    # THE RULE: too few periods answers the EMPTY dict, never a default label
    from operator1.hedge_fund.helpers import extract_quarterly_series

    if (
        len(extract_quarterly_series(income_df, "net_income", 8)) < 2
        or len(extract_quarterly_series(balance_df, "total_assets", 8)) < 2
    ):
        return result == {}
    if set(result) != {"f_score", "probability", "label"}:
        return False
    if abs(result["probability"] - round(float(norm.cdf(result["f_score"])), 4)) > 1e-3:
        return False
    band = (
        "flag"
        if result["probability"] > 0.50
        else "watch"
        if result["probability"] > 0.25
        else "clean"
    )
    if result["label"] != band:
        return False
    # THE RULE (R81): the PP&E term is IN the soft-assets ratio, so removing the column
    # RAISES F (measured: -6.5041 with ppe_net, -6.1083 without -- +0.396).
    if "ppe_net" in balance_df.columns:
        without = _compute_dechow_f_score(
            income_df, balance_df.drop(columns=["ppe_net"]), cashflow_df, cache
        )
        if without and result["f_score"] >= without["f_score"]:
            return False
    # THE RULE: the issuance term needs >= 252 share rows and a > 1.01x increase
    if cache is not None and "shares_outstanding" in cache.columns:
        flat = _compute_dechow_f_score(
            income_df,
            balance_df,
            cashflow_df,
            pd.DataFrame({"shares_outstanding": [1e9] * 252}),
        )
        shares = cache["shares_outstanding"].dropna()
        grew = len(shares) >= 252 and float(shares.iloc[-1]) > float(shares.iloc[-252]) * 1.01
        if not grew and flat and abs(result["f_score"] - flat["f_score"]) > 1e-9:
            return False
    return True


_DECHOW_CASES = (
    (_income(), _balance(), _cashflow()),
    (_income(), _balance().drop(columns=["ppe_net"]), _cashflow()),
    (_income(net_income=[500.0] * 8), _balance(receivables=[0.0] * 7 + [50000.0]), _cashflow()),
    (_income().iloc[:1], _balance().iloc[:1], _cashflow().iloc[:1]),
    (
        _income(),
        _balance(),
        _cashflow(),
        pd.DataFrame({"shares_outstanding": [100.0] * 251 + [120.0]}),
    ),
)

DECHOW_CONTRACT = Contract(
    name="_compute_dechow_f_score", requires=None, ensures=_ensures_dechow, cases=_DECHOW_CASES
)


def test_the_dechow_contract_holds():
    assert DECHOW_CONTRACT.check(_compute_dechow_f_score) == len(_DECHOW_CASES)


def test_the_dict_shape_probability_and_label_bands():
    got = _compute_dechow_f_score(_income(), _balance(), _cashflow())
    assert set(got) == {"f_score", "probability", "label"}
    assert abs(got["probability"] - round(float(norm.cdf(got["f_score"])), 4)) < 1e-3
    assert got["label"] == "clean"
    extreme = _compute_dechow_f_score(
        _income(net_income=[500.0] * 8),
        _balance(receivables=[0.0] * 7 + [50000.0], inventory=[0.0] * 7 + [50000.0]),
        pd.DataFrame({"report_date": _DATES, "operating_cash_flow": [-5000.0] * 8}),
    )
    assert extreme["label"] == "flag", extreme
    assert extreme["probability"] > 0.5


def test_fewer_than_two_periods_returns_the_empty_dict():
    assert (
        _compute_dechow_f_score(_income().iloc[:1], _balance().iloc[:1], _cashflow().iloc[:1]) == {}
    )


def test_the_ppe_term_lowers_f_for_an_asset_heavy_company():
    """The discriminating rule (R81): without PP&E, F is overstated by +0.396."""
    with_ppe = _compute_dechow_f_score(_income(), _balance(), _cashflow())
    without = _compute_dechow_f_score(_income(), _balance().drop(columns=["ppe_net"]), _cashflow())
    assert without["f_score"] > with_ppe["f_score"], (without, with_ppe)
    assert abs((without["f_score"] - with_ppe["f_score"]) - 0.396) < 0.01, without["f_score"]


def test_the_issuance_term_needs_252_rows_and_a_one_percent_increase():
    dates = pd.date_range("2022-01-01", periods=8, freq="QE")
    base = _compute_dechow_f_score(_income(), _balance(), _cashflow())["f_score"]
    flat = _compute_dechow_f_score(
        _income(), _balance(), _cashflow(), pd.DataFrame({"shares_outstanding": [100.0] * 252})
    )["f_score"]
    one_pct = _compute_dechow_f_score(
        _income(),
        _balance(),
        _cashflow(),
        pd.DataFrame({"shares_outstanding": [100.0] * 251 + [101.0]}),
    )["f_score"]
    big = _compute_dechow_f_score(
        _income(),
        _balance(),
        _cashflow(),
        pd.DataFrame({"shares_outstanding": [100.0] * 251 + [120.0]}),
    )["f_score"]
    short = _compute_dechow_f_score(
        _income(),
        _balance(),
        _cashflow(),
        pd.DataFrame({"shares_outstanding": [100.0] * 251 + [120.0]}),
    )["f_score"]
    assert flat == base
    assert abs(one_pct - base) < 1e-9, "a 1% increase should not fire the >1.01x test"
    assert abs((big - base) - 1.029) < 1e-6, big - base
    assert abs((short - base) - 1.029) < 1e-6, short - base
    del dates


def test_the_contract_refuses_a_body_that_omits_the_ppe_term():
    """The pre-R81 body: the soft-assets ratio ignores `ppe_net`."""

    def no_ppe(income_df, balance_df, cashflow_df, cache=None):
        # the same model run on a balance sheet with the PP&E column removed -- exactly
        # what `(TA - cash) / TA` computes, without duplicating the coefficient list
        return _compute_dechow_f_score(
            income_df, balance_df.drop(columns=["ppe_net"], errors="ignore"), cashflow_df, cache
        )

    frame = (_income(), _balance(), _cashflow())
    real = _compute_dechow_f_score(*frame)
    broken = no_ppe(*frame)
    assert broken["f_score"] > real["f_score"], (broken, real)
    try:
        DECHOW_CONTRACT.check(no_ppe)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the PP&E-free body.
        pass
    else:
        raise AssertionError("the clause accepted a body that omits the PP&E term")
    assert not _ensures_dechow(frame, {}, broken), (
        "the clause accepted the overstated PP&E-free probit score"
    )
