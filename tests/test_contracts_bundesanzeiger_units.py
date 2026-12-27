"""R412: two-hundred-and-second and two-hundred-and-third contracts --
`clients.bundesanzeiger_scraper._detect_unit_multiplier` (the TEUR / Mio. scale factor)
and `_detect_statement_type` (which financial statement a German table is).

**202 -- `_detect_unit_multiplier`.** Docstring: "Detect if values are in thousands
(TEUR/Tsd.) or millions (Mio.)." The body checks `mio`/`millionen` **first** -> 1,000,000,
then `teur`/`tsd`/`in tausend` -> 1,000, else 1.0.

Measured and pinned: `Mio. EUR`, `in Mio` and `MILLIONEN` -> **1_000_000**; `TEUR 5`,
`Tsd.` and `in tausend` -> **1_000**; a bare `EUR` and the empty string -> **1.0**; and
**`"mio und teur"` -> 1_000_000** (the million branch wins when both appear, measured).

**The discriminating case is the ordering.** A body testing `teur` first returns **1_000**
for a title that mentions both — a thousand-fold error on every value in that table. The
clause pins the million branch's priority.

**The second discriminating case is the default.** A body returning 1_000 (or raising) for
an unmarked document confuses scale with absence; the default is a documented **1.0**.

**RECORDED DIVERGENCE (no edit):** `"Milliarden"` (billions) returns **1.0** — the docstring
names only thousands and millions, and there is no billion branch. Recorded as a limit of
the stated rule rather than changed, because guessing 1e9 would be a new behaviour for a
unit the function was never written to recognise.

**203 -- `_detect_statement_type`.** Docstring: "Detect which financial statement a table
represents." The body iterates `_SECTION_KEYWORDS` (`balance`, `income`, `cashflow`) and
returns the first type whose **any keyword is a substring** of the lowercased text; nothing
matches -> the empty string.

Measured and pinned: `Bilanz` -> `balance`, `Gewinn- und Verlustrechnung` -> `income`,
`Kapitalflussrechnung` -> `cashflow`, and `Anhang` / `something` / the empty string ->
**`""`** (no statement, never a default label).

**The discriminating case is the empty fall-through.** A body defaulting to `balance`
(or `income`) labels an unrecognised German page as a statement; the clause pins the
`""`. The clause also pins the **dictionary priority**: `balance` is checked first, so a
text carrying both a balance keyword and an income keyword classifies as `balance`.

NOT pinned here: `_parse_german_number` (R410), `_parse_fiscal_dates`/`_classify_filing`
(R411) and the scraper's HTTP paths.
"""

from __future__ import annotations

import numbers

from operator1.clients.bundesanzeiger_scraper import (
    _SECTION_KEYWORDS,
    _detect_statement_type,
    _detect_unit_multiplier,
)
from operator1.contracts import Contract, ContractViolation


def _ensures_multiplier(args, _kwargs, result) -> bool:
    (html_text,) = args
    # the branches return the int literals 1_000_000 / 1_000 and the float 1.0, so the
    # clause must accept any number rather than demanding float
    if not isinstance(result, numbers.Real):
        return False
    lower = html_text.lower()
    # THE RULE: the million branch is tested FIRST and wins when both appear
    if "mio" in lower or "millionen" in lower:
        return result == 1_000_000
    # THE RULE: the thousand branch
    if "teur" in lower or "tsd" in lower or "in tausend" in lower:
        return result == 1_000
    # THE RULE: no unit marker is the identity scale, not a guess
    return result == 1.0


_MULTIPLIER_CASES = (
    "Mio. EUR",
    "in Mio",
    "MILLIONEN",
    "TEUR 5",
    "Tsd.",
    "in tausend",
    "EUR",
    "",
    "mio und teur",
    "Milliarden",
)

MULTIPLIER_CONTRACT = Contract(
    name="_detect_unit_multiplier",
    requires=None,
    ensures=_ensures_multiplier,
    cases=tuple((t,) for t in _MULTIPLIER_CASES),
)


def _ensures_statement_type(args, _kwargs, result) -> bool:
    (table_text,) = args
    if result not in ("balance", "income", "cashflow", ""):
        return False
    lower = table_text.lower()
    # THE RULE: the first type in _SECTION_KEYWORDS with ANY matching keyword wins
    for stmt_type, keywords in _SECTION_KEYWORDS.items():
        if any(kw in lower for kw in keywords):
            return result == stmt_type
    # THE RULE: nothing matched -> the empty string, never a default label
    return result == ""


_STATEMENT_CASES = (
    "Bilanz",
    "Aktiva und Passiva",
    "Gewinn- und Verlustrechnung",
    "GuV",
    "Kapitalflussrechnung",
    "Finanzlage",
    "Anhang",
    "something",
    "",
    "Bilanz und Gewinn- und Verlustrechnung",
)

STATEMENT_CONTRACT = Contract(
    name="_detect_statement_type",
    requires=None,
    ensures=_ensures_statement_type,
    cases=tuple((t,) for t in _STATEMENT_CASES),
)


def test_the_two_german_scraper_contracts_hold():
    assert MULTIPLIER_CONTRACT.check(_detect_unit_multiplier) == len(_MULTIPLIER_CASES)
    assert STATEMENT_CONTRACT.check(_detect_statement_type) == len(_STATEMENT_CASES)


def test_the_multiplier_branches_and_the_million_priority():
    assert _detect_unit_multiplier("Mio. EUR") == 1_000_000
    assert _detect_unit_multiplier("in Mio") == 1_000_000
    assert _detect_unit_multiplier("MILLIONEN") == 1_000_000
    assert _detect_unit_multiplier("TEUR 5") == 1_000
    assert _detect_unit_multiplier("Tsd.") == 1_000
    assert _detect_unit_multiplier("in tausend") == 1_000
    # both markers present -> the million branch wins
    assert _detect_unit_multiplier("mio und teur") == 1_000_000
    # no marker -> the identity scale, not a guess
    assert _detect_unit_multiplier("EUR") == 1.0
    assert _detect_unit_multiplier("") == 1.0


def test_a_billion_is_not_recognised():
    """RECORDED: the docstring names only thousands and millions."""
    assert _detect_unit_multiplier("Milliarden") == 1.0


def test_the_statement_types_and_the_empty_fall_through():
    assert _detect_statement_type("Bilanz") == "balance"
    assert _detect_statement_type("Aktiva und Passiva") == "balance"
    assert _detect_statement_type("Gewinn- und Verlustrechnung") == "income"
    assert _detect_statement_type("GuV") == "income"
    assert _detect_statement_type("Kapitalflussrechnung") == "cashflow"
    assert _detect_statement_type("Finanzlage") == "balance"
    # nothing recognised -> no label
    assert _detect_statement_type("Anhang") == ""
    assert _detect_statement_type("something") == ""
    assert _detect_statement_type("") == ""
    # the dictionary priority: balance is checked before income
    assert _detect_statement_type("Bilanz und Gewinn- und Verlustrechnung") == "balance"


def test_the_multiplier_contract_refuses_the_thousand_first_order():
    def thousand_first(html_text: str) -> float:
        """The broken shape: TEUR tested before Mio., so `mio und teur` becomes 1000."""
        lower = html_text.lower()
        if "teur" in lower or "tsd" in lower or "in tausend" in lower:
            return 1_000.0
        if "mio" in lower or "millionen" in lower:
            return 1_000_000.0
        return 1.0

    assert thousand_first("mio und teur") == 1000.0, "the real body returns 1_000_000"
    try:
        MULTIPLIER_CONTRACT.check(thousand_first)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the thousand-first order.
        pass
    else:
        raise AssertionError("the clause accepted the thousand-first ordering")


def test_the_multiplier_contract_refuses_a_thousand_default():
    def thousand_default(html_text: str) -> float:
        """The broken shape: an unmarked document reads as thousands."""
        lower = html_text.lower()
        if "mio" in lower or "millionen" in lower:
            return 1_000_000.0
        return 1_000.0

    assert thousand_default("EUR") == 1000.0, "the real body returns 1.0"
    try:
        MULTIPLIER_CONTRACT.check(thousand_default)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the thousand default.
        pass
    else:
        raise AssertionError("the clause accepted a 1000 default")


def test_the_statement_contract_refuses_a_default_label():
    def default_balance(table_text: str) -> str:
        """The broken shape: an unrecognised page is labelled `balance`."""
        lower = table_text.lower()
        for stmt_type, keywords in _SECTION_KEYWORDS.items():
            if any(kw in lower for kw in keywords):
                return stmt_type
        return "balance"

    assert default_balance("Anhang") == "balance", "the real body returns ''"
    try:
        STATEMENT_CONTRACT.check(default_balance)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the default label.
        pass
    else:
        raise AssertionError("the clause accepted a default statement label")
