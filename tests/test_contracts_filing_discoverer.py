"""R374: hundred-and-thirty-ninth contract -- `filing_discoverer`'s two filing-type
classifiers and the DIFFERENT precedence orders they deliberately use.

The two docstrings state the same job for two markets:

    _classify_bse_filing_type: "Classify BSE filing as annual, quarterly, or interim."
    with the inline comment "Check half year / six months BEFORE 'year ended' to avoid
    false match", and a fall-through default of "quarterly".

    _classify_jse_filing_type: "Classify JSE filing as annual, interim, or quarterly."
    annual checked FIRST ("annual" / "year ended" / "year ending"), then interim ("interim"
    / "half" / "six months"), then quarterly, with a fall-through default of "annual".

Measured and pinned:

* **the orders differ, and each is what the code intends**: for a subject containing BOTH
  "annual" and "half year", BSE answers **interim** (its documented precedence) while JSE
  answers **annual** (its own order); `"Financial results for the half year ended
  September 30"` -> BSE **interim**, JSE **annual**;
* **the fall-through defaults differ**: an unrecognised subject (and `""`) -> BSE
  **quarterly**, JSE **annual**;
* both are **case-insensitive** (`"HALF YEAR RESULTS"` -> interim, `"ANNUAL REPORT"` ->
  annual);
* a pure-quarter string (`"quarter ended"`) is **quarterly** for both; a pure six-month
  string (`"six months ended"`) is **interim** for both.

**The discriminating case is the precedence for a mixed string.** A body that checked the
keywords in the other order still returns one of the three labels and would mislabel a
**half-year filing as annual** on BSE (whose comment says explicitly why the half-year
test comes first). The clause pins each market's own order and default.

NOT pinned here: the BSE/JSE discoverers' network calls, `_parse_*_report_date` and
`try_filing_extraction`.
"""

from __future__ import annotations

from operator1.clients.filing_discoverer import (
    _classify_bse_filing_type,
    _classify_jse_filing_type,
)
from operator1.contracts import Contract, ContractViolation


def _ensures_bse(args, _kwargs, result) -> bool:
    subject = args[0]
    if result not in {"annual", "quarterly", "interim"}:
        return False
    lower = subject.lower()
    # THE RULE: half-year / six-months FIRST (the inline comment), then annual, then quarter
    if "half year" in lower or "six months" in lower:
        return result == "interim"
    if "year ended" in lower or "annual" in lower:
        return result == "annual"
    if "quarter" in lower:
        return result == "quarterly"
    # THE RULE: the documented fall-through default
    return result == "quarterly"


def _ensures_jse(args, _kwargs, result) -> bool:
    title = args[0]
    if result not in {"annual", "interim", "quarterly"}:
        return False
    lower = title.lower()
    # THE RULE: annual FIRST here (the reverse of BSE)
    if "annual" in lower or "year ended" in lower or "year ending" in lower:
        return result == "annual"
    if "interim" in lower or "half" in lower or "six months" in lower:
        return result == "interim"
    if "quarter" in lower or "three months" in lower:
        return result == "quarterly"
    return result == "annual"


_SUBJECTS = (
    "Financial results for the half year ended September 30",
    "Annual Report year ended March 31",
    "Results for the quarter ended June 30",
    "Results for six months ended",
    "Unaudited results for the quarter",
    "annual half year results",
    "HALF YEAR RESULTS",
    "something unrelated",
    "",
)

BSE_CONTRACT = Contract(
    name="_classify_bse_filing_type",
    requires=None,
    ensures=_ensures_bse,
    cases=tuple((s,) for s in _SUBJECTS),
)
JSE_CONTRACT = Contract(
    name="_classify_jse_filing_type",
    requires=None,
    ensures=_ensures_jse,
    cases=tuple((s,) for s in _SUBJECTS),
)


def test_the_two_contracts_hold():
    assert BSE_CONTRACT.check(_classify_bse_filing_type) == len(_SUBJECTS)
    assert JSE_CONTRACT.check(_classify_jse_filing_type) == len(_SUBJECTS)


def test_the_precedence_orders_differ_and_each_is_the_documented_one():
    """The discriminating rule: a mixed 'annual half year' string."""
    mixed = "annual half year results"
    assert _classify_bse_filing_type(mixed) == "interim", "BSE checks half-year first"
    assert _classify_jse_filing_type(mixed) == "annual", "JSE checks annual first"
    half = "Financial results for the half year ended September 30"
    assert _classify_bse_filing_type(half) == "interim"
    assert _classify_jse_filing_type(half) == "annual"


def test_the_fallthrough_defaults_differ():
    assert _classify_bse_filing_type("something unrelated") == "quarterly"
    assert _classify_bse_filing_type("") == "quarterly"
    assert _classify_jse_filing_type("something unrelated") == "annual"
    assert _classify_jse_filing_type("") == "annual"


def test_both_classifiers_are_case_insensitive():
    assert _classify_bse_filing_type("HALF YEAR RESULTS") == "interim"
    assert _classify_bse_filing_type("ANNUAL REPORT") == "annual"
    assert _classify_jse_filing_type("HALF YEAR RESULTS") == "interim"
    assert _classify_jse_filing_type("ANNUAL REPORT") == "annual"


def test_a_pure_quarter_and_a_pure_six_month_agree_on_both():
    assert _classify_bse_filing_type("quarter ended") == "quarterly"
    assert _classify_jse_filing_type("quarter ended") == "quarterly"
    assert _classify_bse_filing_type("six months ended") == "interim"
    assert _classify_jse_filing_type("six months ended") == "interim"


def test_the_contract_refuses_a_bse_body_with_the_reversed_precedence():
    def annual_first(subject: str) -> str:
        """The BSE body with JSE's precedence: half-year loses to 'annual'."""
        lower = subject.lower()
        if "year ended" in lower or "annual" in lower:
            return "annual"
        if "half year" in lower or "six months" in lower:
            return "interim"
        if "quarter" in lower:
            return "quarterly"
        return "quarterly"

    mixed = "annual half year results"
    assert annual_first(mixed) == "annual"
    assert _classify_bse_filing_type(mixed) == "interim"
    try:
        BSE_CONTRACT.check(annual_first)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the reversed BSE precedence.
        pass
    else:
        raise AssertionError("the clause accepted the reversed BSE precedence")
    assert not _ensures_bse((mixed,), {}, annual_first(mixed)), (
        "the clause accepted `annual` for BSE's mixed-string case"
    )
