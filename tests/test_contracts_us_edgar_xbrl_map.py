"""R415: two-hundred-and-sixth contract -- `clients.us_edgar.USEdgarClient._map_xbrl_concept`,
the US-GAAP XBRL concept-name to canonical-field mapper.

The docstring states the input shape with an example: "edgartools v5.15+ uses XBRL concept
names as DataFrame index, e.g. 'RevenueFromContractWithCustomerExcludingAssessedTax'." The
body lowercases the name, picks **one of three tables by `statement_type`** (`income`,
`balance`, `cashflow`), and returns the table's canonical value or None.

Measured and pinned:

* **the docstring's own example** -> `revenue`; `Revenues` -> `revenue`;
  `Assets` -> `total_assets`; `StockholdersEquity` -> `total_equity`;
  `NetCashProvidedByUsedInOperatingActivities` -> `operating_cash_flow`;
* **the lookup is case-insensitive** \u2014 `REVENUES` -> `revenue` (the body lowercases
  first);
* **the statement_type selects the table** \u2014 `Revenues` is `revenue` under `income`,
  **None** under `balance`/`cashflow`/`\"\"`/`other`; `Assets` is None under `income`;
* **an unknown concept is None** \u2014 `UnknownConcept` and the empty string both give None
  (never a default field).

**The discriminating case is the statement gate.** A body that searched all three tables
(ignoring `statement_type`) returns `revenue` for `Revenues` under `balance` \u2014 the same
concept name exists in different statements with different meanings, so a cross-statement
lookup can silently assign the wrong line. The clause pins the three None answers.

**The second discriminating case is the lowercasing.** A body doing an exact (case-sensitive)
dict lookup returns **None** for `REVENUES`; the real body lowercases first and returns
`revenue`.

NOT pinned here: `_map_edgartools_concept` (the larger edgartools map),
`_parse_edgartools_period` (R414), `_llm_resolve_unmapped_concepts` and the rest of the
client.
"""

from __future__ import annotations

from operator1.clients.us_edgar import USEdgarClient
from operator1.contracts import Contract, ContractViolation

#: The concepts the map must answer, per statement (names as edgartools emits them).
_INCOME = {
    "RevenueFromContractWithCustomerExcludingAssessedTax": "revenue",
    "Revenues": "revenue",
    "CostOfRevenue": "cost_of_revenue",
    "GrossProfit": "gross_profit",
    "OperatingIncomeLoss": "operating_income",
    "NetIncomeLoss": "net_income",
    "IncomeTaxExpenseBenefit": "taxes",
    "InterestExpense": "interest_expense",
    "ResearchAndDevelopmentExpense": "research_and_development",
    "EarningsPerShareBasic": "eps_basic",
    "EarningsPerShareDiluted": "eps_diluted",
    "DepreciationAndAmortization": "depreciation_amortization",
}
_BALANCE = {
    "Assets": "total_assets",
    "Liabilities": "total_liabilities",
    "StockholdersEquity": "total_equity",
    "AssetsCurrent": "current_assets",
    "LiabilitiesCurrent": "current_liabilities",
    "CashAndCashEquivalentsAtCarryingValue": "cash_and_equivalents",
    "LongTermDebt": "long_term_debt",
    "ShortTermBorrowing": "short_term_debt",
    "RetainedEarningsAccumulatedDeficit": "retained_earnings",
    "Goodwill": "goodwill",
    "AccountsReceivableNetCurrent": "receivables",
    "InventoryNet": "inventory",
    "AccountsPayableCurrent": "payables",
    "CommonStockSharesOutstanding": "shares_outstanding",
    "PropertyPlantAndEquipmentNet": "ppe_net",
}
_CASHFLOW = {
    "NetCashProvidedByUsedInOperatingActivities": "operating_cash_flow",
    "NetCashProvidedByUsedInInvestingActivities": "investing_cf",
    "NetCashProvidedByUsedInFinancingActivities": "financing_cf",
    "PaymentsToAcquirePropertyPlantAndEquipment": "capex",
    "DepreciationDepletionAndAmortization": "depreciation_amortization",
    "PaymentsOfDividends": "dividends_paid",
    "PaymentsForRepurchaseOfCommonStock": "buybacks",
    "StockBasedCompensation": "stock_based_comp",
}

_CASES = (
    tuple((name, "income") for name in _INCOME)
    + tuple((name, "balance") for name in _BALANCE)
    + tuple((name, "cashflow") for name in _CASHFLOW)
    # the statement gate: a concept valid in one statement is None in the others
    + (
        ("Revenues", "balance"),
        ("Revenues", "cashflow"),
        ("Revenues", ""),
        ("Revenues", "other"),
        ("Assets", "income"),
        ("Assets", "cashflow"),
        ("NetCashProvidedByUsedInOperatingActivities", "income"),
        # the lowercasing
        ("REVENUES", "income"),
        ("assets", "balance"),
        # unknowns are None, never a default
        ("UnknownConcept", "income"),
        ("", "income"),
    )
)


def _ensures_xbrl(args, _kwargs, result) -> bool:
    xbrl_name, statement_type = args[0], args[1]
    if result is not None and not isinstance(result, str):
        return False
    table = {"income": _INCOME, "balance": _BALANCE, "cashflow": _CASHFLOW}.get(statement_type)
    # THE RULE: an unknown statement_type has no table -> None
    if table is None:
        return result is None
    # the tables above use edgartools' mixed-case names; the body lowercases the input
    lowered = {k.lower(): v for k, v in table.items()}
    expected = lowered.get(xbrl_name.lower())
    # THE RULE: an unknown concept is None (never a default field)
    return result == expected


XBRL_CONTRACT = Contract(
    name="_map_xbrl_concept", requires=None, ensures=_ensures_xbrl, cases=_CASES
)


def test_the_xbrl_concept_contract_holds():
    assert XBRL_CONTRACT.check(USEdgarClient._map_xbrl_concept) == len(_CASES)


def test_the_docstring_example_and_the_three_tables():
    m = USEdgarClient._map_xbrl_concept
    assert m("RevenueFromContractWithCustomerExcludingAssessedTax", "income") == "revenue"
    assert m("Revenues", "income") == "revenue"
    assert m("Assets", "balance") == "total_assets"
    assert m("StockholdersEquity", "balance") == "total_equity"
    assert m("NetCashProvidedByUsedInOperatingActivities", "cashflow") == "operating_cash_flow"


def test_the_lookup_lowercases_the_name():
    m = USEdgarClient._map_xbrl_concept
    assert m("REVENUES", "income") == "revenue"
    assert m("assets", "balance") == "total_assets"
    # mixed case also matches (the name is lowered first)
    assert m("ReVeNuEs", "income") == "revenue"


def test_the_statement_type_gates_the_lookup():
    """The discriminating rule: the same name in another statement is None."""
    m = USEdgarClient._map_xbrl_concept
    assert m("Revenues", "balance") is None
    assert m("Revenues", "cashflow") is None
    assert m("Revenues", "") is None
    assert m("Revenues", "other") is None
    assert m("Assets", "income") is None
    assert m("Assets", "cashflow") is None
    assert m("NetCashProvidedByUsedInOperatingActivities", "income") is None


def test_an_unknown_concept_is_none_not_a_default():
    m = USEdgarClient._map_xbrl_concept
    assert m("UnknownConcept", "income") is None
    assert m("", "income") is None


def test_the_contract_refuses_a_cross_statement_search():
    def cross_statement(xbrl_name: str, statement_type: str) -> str | None:
        """The broken shape: every table searched regardless of statement_type."""
        lowered = xbrl_name.lower()
        for table in (_INCOME, _BALANCE, _CASHFLOW):
            for name, canonical in table.items():
                if name.lower() == lowered:
                    return canonical
        return None

    assert cross_statement("Revenues", "balance") == "revenue", "the real body returns None"
    try:
        XBRL_CONTRACT.check(cross_statement)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the cross-statement search.
        pass
    else:
        raise AssertionError("the clause accepted a cross-statement lookup")


def test_the_contract_refuses_a_case_sensitive_lookup():
    def exact_case(xbrl_name: str, statement_type: str) -> str | None:
        """The broken shape: no lowercasing, so REVENUES misses."""
        table = {"income": _INCOME, "balance": _BALANCE, "cashflow": _CASHFLOW}.get(statement_type)
        return table.get(xbrl_name) if table else None

    assert exact_case("REVENUES", "income") is None, "the real body returns revenue"
    try:
        XBRL_CONTRACT.check(exact_case)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the case-sensitive lookup.
        pass
    else:
        raise AssertionError("the clause accepted a case-sensitive lookup")
