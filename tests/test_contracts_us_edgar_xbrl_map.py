"""R415: two-hundred-and-sixth contract -- **SUPERSEDED by Arelle ingestion (R551)**.

The subject of this contract, `clients.us_edgar.USEdgarClient._map_xbrl_concept`, was
DELETED in R551 (Step 4 of `plans/arelle-us-xbrl-migration-plan.md`). PART 5 of that plan
says a superseded row is marked, not silently removed, so this file is kept as the record
of what the hand table WAS and which rule replaced it.

**Where the rule lives now:** the ONE canonical table, `canonical_translator._USGAAP_MAP`,
reached through `_map_concept`. The invariant this contract pinned -- a concept maps to its
canonical field, an unknown concept maps to nothing, and a name valid in one statement is
not silently taken from another -- is now covered by
`tests/test_contracts_arelle_statements.py::test_the_rows_translate_through_the_existing_usgaap_map`
and `tests/test_contracts_usgaap_port_set.py` (the 5 concepts the hand table knew that
`_USGAAP_MAP` was dropping: `us-gaap:PropertyPlantAndEquipmentNet` -> `ppe_net`,
`us-gaap:CommercialPaper` -> `short_term_debt`, and 3 more).

The tests below are converted to assertions that the deletion HAPPENED, so the file still
fails if the old path is ever reinstated.

--- original R415 contract text follows ---

`clients.us_edgar.USEdgarClient._map_xbrl_concept`, the US-GAAP XBRL concept-name to
canonical-field mapper.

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

# ---------------------------------------------------------------------------
# The record of the hand table (kept: it is the evidence of what was deleted)
# ---------------------------------------------------------------------------

_INCOME_NAMES = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "CostOfRevenue",
    "GrossProfit",
)
_BALANCE_NAMES = ("Assets", "StockholdersEquity")
_CASHFLOW_NAMES = ("NetCashProvidedByUsedInOperatingActivities",)


# ---------------------------------------------------------------------------
# The tests: the subject is GONE, and the rule it protected has a live owner
# ---------------------------------------------------------------------------


def test_the_hand_table_is_deleted() -> None:
    """R551 / Step 4: the mapper is deleted, not merely unused.

    A reinstated `_map_xbrl_concept` would bring back a SECOND canonical mapping table --
    the exact duplication `_USGAAP_MAP` exists to prevent (clause 14).
    """
    from operator1.clients.us_edgar import USEdgarClient

    for name in (
        "_map_xbrl_concept",
        "_map_edgartools_concept",
        "_fetch_statement_edgartools",
        "_fetch_statement_fallback",
        "_fetch_companyfacts_direct",
    ):
        assert not hasattr(USEdgarClient, name), f"{name} is back: Step 4 was undone"


def test_the_concept_mapping_rule_has_a_live_owner() -> None:
    """The rule this contract pinned is not lost -- it moved to the ONE canonical table."""
    from operator1.clients.canonical_translator import _USGAAP_MAP, _map_concept

    assert _map_concept("us-gaap:Revenues", _USGAAP_MAP) == "revenue"
    assert _map_concept("us-gaap:Assets", _USGAAP_MAP) == "total_assets"
    # an unknown concept maps to nothing, never to a default field
    assert _map_concept("us-gaap:UnknownConcept", _USGAAP_MAP) == ""
    # the 5 concepts the hand table knew and the map was dropping (R537)
    assert _map_concept("us-gaap:PropertyPlantAndEquipmentNet", _USGAAP_MAP) == "ppe_net"
    assert _map_concept("us-gaap:CommercialPaper", _USGAAP_MAP) == "short_term_debt"
