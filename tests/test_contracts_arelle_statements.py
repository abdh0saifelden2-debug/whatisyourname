"""R532: three-hundred-and-twenty-third contract -- Step 2 of the Arelle plan: the facts
become the statement frames the pipeline already takes.

The hand-off the operator asked about ("can Arelle give the data to the next stage"):

    ModelXbrl -> facts() -> statement_rows() -> translate_financials()
              -> pivot_to_canonical_wide() -> CacheHandler.build_from_filings(...)

`statement_rows` emits the EXACT row shape `_fetch_statement_edgartools` produced
(`concept`, `value`, `filing_date`, `report_date`, `period_type`, `form`), so nothing
downstream changes and `translate_financials` maps `us-gaap:...` QNames through the
`_USGAAP_MAP` that ALREADY exists (clause 14: one canonical table, not a second one).

Two rules make the selection exact rather than a proxy, and both are pinned here:

* **statement classification from the filing's own presentation roles** -- the committed
  fixture's `_pre.xml` has 50 roles incl.
  `CONDENSEDCONSOLIDATEDSTATEMENTSOFOPERATIONSUnaudited`,
  `CONDENSEDCONSOLIDATEDBALANCESHEETSUnaudited`,
  `CONDENSEDCONSOLIDATEDSTATEMENTSOFCASHFLOWSUnaudited`; `_statement_of_role` classifies
  those and returns '' for `CoverPage`.
* **consolidated selection by `context.qnameDims`** -- measured on the fixture: 150 of 161
  contexts carry dimensions. A dimensional fact is a segment/product/geography figure, and
  the whole point of the rule is that it must not masquerade as the total (the data-loss
  class `tests/test_pit_us_edgar.py:105` documents).

What this does NOT claim: Arelle is not installed here (hunt hardening H3 blocks installs),
so these tests drive `statement_rows` through a stub whose attribute names were read from
the 2.49.0 wheel (`model.roleTypes`, `model.relationshipSet(XbrlConst.parentChild, role)`,
`.modelRelationships`, `rel.fromModelObject/toModelObject.qname`, `fact.context.qnameDims`).
"""

from __future__ import annotations

from datetime import date

from operator1.clients.arelle_facts import _statement_of_role, statement_rows

# ---------------------------------------------------------------------------
# A stub that mirrors Arelle's relationship/context structure (names read from the wheel)
# ---------------------------------------------------------------------------


_DIMS = {}


class _QN:
    def __init__(self, name: str) -> None:
        self._name = name

    def __str__(self) -> str:  # Arelle's QName stringifies to prefix:local
        return self._name


class _Concept:
    def __init__(self, qname: str) -> None:
        self.qname = _QN(qname)


class _Rel:
    def __init__(self, from_name: str, to_name: str) -> None:
        self.fromModelObject = _Concept(from_name)
        self.toModelObject = _Concept(to_name)


class _RelSet:
    def __init__(self, rels) -> None:
        self.modelRelationships = rels


class _RoleType:
    def __init__(self, definition: str) -> None:
        self.definition = definition


class _Context:
    def __init__(self, end: date, dims: dict | None = None) -> None:
        self.endDate = end
        self.instantDate = end
        self.qnameDims = dims or {}


class _Fact:
    def __init__(self, qname: str, value, context: _Context, is_nil: bool = False) -> None:
        self.qname = _QN(qname)
        self.value = value
        self.context = context
        self.isNil = is_nil
        self.unitID = "usd"


_INCOME_ROLE = "http://apple.com/role/CONDENSEDCONSOLIDATEDSTATEMENTSOFOPERATIONSUnaudited"
_BALANCE_ROLE = "http://apple.com/role/CONDENSEDCONSOLIDATEDBALANCESHEETSUnaudited"
_CASHFLOW_ROLE = "http://apple.com/role/CONDENSEDCONSOLIDATEDSTATEMENTSOFCASHFLOWSUnaudited"


class _Model:
    """roleTypes + relationshipSet, exactly as Arelle exposes them."""

    def __init__(self, facts_list) -> None:
        # list, not dict -- Arelle 2.49 `self.facts: list[ModelFact] = []`
        self.facts = list(facts_list)
        self.roleTypes = {
            _INCOME_ROLE: [
                _RoleType("CONDENSED CONSOLIDATED STATEMENTS OF OPERATIONS (Unaudited)")
            ],
            _BALANCE_ROLE: [_RoleType("CONDENSED CONSOLIDATED BALANCE SHEETS (Unaudited)")],
            _CASHFLOW_ROLE: [_RoleType("CONDENSED CONSOLIDATED STATEMENTS OF CASH FLOWS")],
        }
        self._rels = {
            _INCOME_ROLE: [
                _Rel(
                    "us-gaap:Revenues",
                    "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
                )
            ],
            _BALANCE_ROLE: [_Rel("us-gaap:Assets", "us-gaap:AssetsCurrent")],
            _CASHFLOW_ROLE: [
                _Rel("us-gaap:NetCashProvidedByUsedInOperatingActivities", "us-gaap:Ppe")
            ],
        }

    def relationshipSet(self, _arcrole, role):
        return _RelSet(self._rels.get(role, []))


def _revenue() -> _Fact:
    return _Fact(
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        "391036000000",
        _Context(date(2026, 6, 27)),
    )


def _segment_revenue() -> _Fact:
    return _Fact(
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        "1000000",
        _Context(date(2026, 6, 27), dims={"srt:ProductOrServiceAxis": object()}),
    )


def _assets() -> _Fact:
    return _Fact("us-gaap:Assets", "331000000000", _Context(date(2026, 6, 27)))


def _ocf() -> _Fact:
    return _Fact(
        "us-gaap:NetCashProvidedByUsedInOperatingActivities",
        "110000000000",
        _Context(date(2026, 3, 28)),
    )


def _text_fact() -> _Fact:
    return _Fact("us-gaap:Revenues", "not a number", _Context(date(2026, 6, 27)))


# ---------------------------------------------------------------------------
# 1. Statement classification comes from the filing's own roles
# ---------------------------------------------------------------------------


def test_the_fixture_role_names_classify_correctly() -> None:
    """The literal role names measured in the committed fixture's _pre.xml."""
    assert _statement_of_role("CONDENSEDCONSOLIDATEDSTATEMENTSOFOPERATIONSUnaudited") == "income"
    assert _statement_of_role("CONDENSEDCONSOLIDATEDBALANCESHEETSUnaudited") == "balance"
    assert _statement_of_role("CONDENSEDCONSOLIDATEDSTATEMENTSOFCASHFLOWSUnaudited") == "cashflow"
    assert _statement_of_role("CoverPage") == ""
    assert _statement_of_role("") == ""


def test_a_concept_lands_in_the_statement_whose_role_lists_it() -> None:
    out = statement_rows(_Model([_revenue(), _assets(), _ocf()]), filing_date="2026-07-31")
    assert set(out) == {"income", "balance", "cashflow"}
    assert list(out["income"]["concept"]) == [
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"
    ]
    assert list(out["balance"]["concept"]) == ["us-gaap:Assets"]
    assert list(out["cashflow"]["concept"]) == [
        "us-gaap:NetCashProvidedByUsedInOperatingActivities"
    ]


# ---------------------------------------------------------------------------
# 2. The dimensional filter: exactly, by context.qnameDims
# ---------------------------------------------------------------------------


def test_a_dimensional_fact_is_not_the_total() -> None:
    """150 of the fixture's 161 contexts carry dimensions -- this is not an edge case."""
    out = statement_rows(_Model([_revenue(), _segment_revenue()]))
    assert list(out["income"]["value"]) == [391036000000.0]
    assert len(out["income"]) == 1, "segment revenue must not masquerade as total revenue"


def test_no_dimensions_means_no_drop() -> None:
    """The complementary control: an undimensioned fact stays."""
    out = statement_rows(_Model([_revenue()]))
    assert len(out["income"]) == 1


# ---------------------------------------------------------------------------
# 3. The row shape is the one the pipeline already consumes
# ---------------------------------------------------------------------------


def test_the_row_shape_matches_the_edgartools_producer() -> None:
    """Exactly the six columns, so translate_financials and downstream do not change."""
    out = statement_rows(_Model([_revenue()]), filing_date="2026-07-31", form="10-Q")
    assert list(out["income"].columns) == [
        "concept",
        "value",
        "filing_date",
        "report_date",
        "period_type",
        "form",
    ]


def test_an_annual_form_sets_period_type_annual() -> None:
    annual = statement_rows(_Model([_revenue()]), filing_date="2026-11-03", form="10-K")
    quarterly = statement_rows(_Model([_revenue()]), filing_date="2026-07-31", form="10-Q")
    assert annual["income"]["period_type"].iloc[0] == "annual"
    assert quarterly["income"]["period_type"].iloc[0] == "quarterly"


def test_a_non_numeric_fact_is_not_a_statement_row() -> None:
    """A text note has no place in a numeric statement frame."""
    out = statement_rows(_Model([_revenue(), _text_fact()]))
    assert list(out["income"]["value"]) == [391036000000.0]


def test_the_report_date_is_the_context_end_date() -> None:
    out = statement_rows(_Model([_revenue()]))
    assert out["income"]["report_date"].iloc[0] == "2026-06-27"


# ---------------------------------------------------------------------------
# 4. The hand-off actually reaches the canonical translator that already exists
# ---------------------------------------------------------------------------


def test_the_rows_translate_through_the_existing_usgaap_map() -> None:
    """The point of the row shape: `translate_financials` maps the QName, no new table.

    `_USGAAP_MAP` already maps `us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax`
    -> `revenue` (canonical_translator.py:527), and the market key for US is
    `us_sec_edgar`. Measured here end to end, which proves the hand-off is real and not a
    shape that merely looks right.
    """
    from operator1.clients.canonical_translator import translate_financials

    out = statement_rows(_Model([_revenue(), _assets()]), filing_date="2026-07-31")
    translated = translate_financials(out["income"], "us_sec_edgar", "income")
    assert "canonical_name" in translated.columns
    assert "revenue" in set(translated["canonical_name"])


def test_the_translated_frame_pivots_to_wide_for_the_cache_handler() -> None:
    """`pivot_to_canonical_wide` is what `CacheHandler.build_from_filings` takes."""
    from operator1.clients.canonical_translator import pivot_to_canonical_wide, translate_financials

    out = statement_rows(_Model([_revenue(), _assets()]), filing_date="2026-07-31")
    wide = pivot_to_canonical_wide(
        translate_financials(out["income"], "us_sec_edgar", "income"), date_col="report_date"
    )
    assert "revenue" in wide.columns
    assert len(wide) >= 1


def test_an_empty_model_yields_empty_frames_not_an_error() -> None:
    out = statement_rows(_Model([]))
    assert all(df.empty for df in out.values())


def test_a_fact_with_no_context_is_skipped() -> None:
    """A tuple fact has no context; it cannot be dated, so it is not a statement row."""

    class _NoCtx(_Fact):
        def __init__(self):
            self.qname = _QN("us-gaap:Assets")
            self.value = "1"
            self.context = None
            self.isNil = False

    out = statement_rows(_Model([_NoCtx()]))
    assert out["balance"].empty


# ---------------------------------------------------------------------------
# 5. Clause 12: prove the checks can fail
# ---------------------------------------------------------------------------


def test_the_dimensional_filter_can_fail() -> None:
    """Clause 12: hide the dimensions and the segment fact reappears as a second row.

    The positive control for `test_a_dimensional_fact_is_not_the_total`: it proves the
    filter is what removed the row, not something else in the pipeline.
    """

    class _NoDimsCtx:
        def __init__(self, end: date) -> None:
            self.endDate = end
            self.instantDate = end
            self.qnameDims = {}  # the pre-fix state: no dimension metadata to look at

    seg = _Fact(
        "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax",
        "1000000",
        _NoDimsCtx(date(2026, 6, 27)),
    )
    out = statement_rows(_Model([_revenue(), seg]))
    assert len(out["income"]) == 2, (
        "with qnameDims empty the duplicate must appear -- otherwise the filter in "
        "test_a_dimensional_fact_is_not_the_total proves nothing"
    )
