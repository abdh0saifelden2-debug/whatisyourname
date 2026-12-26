"""R233: third contract -- `sector_mapper.normalize_sector`.

The rule has four cases, and all four are in the docstring as prose:

    "Handles SIC-based labels ("Electronic Computers"), GICS labels ("Information
     Technology"), and free-form strings. Returns one of: technology, ... materials,
     or the original string lowercased if no match is found."

The clause pins all four, plus the two properties a caller actually relies on:

* **Every answer is lowercase.** Section keys downstream are lowercase.
* **A standards name is returned unchanged** -- `normalize` is idempotent on its own
  output. A mapping that returns something it will not accept back is how a sector
  silently falls into "other".

The falsification test rebuilds the two bodies that would break those: one that returns
the input verbatim (no normalisation), one that matches on the raw string instead of the
lowercased one.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.sector_mapper import _KEYWORD_TO_SECTOR, normalize_sector

STANDARD = (
    "technology",
    "communication_services",
    "financial_services",
    "healthcare",
    "energy",
    "consumer_discretionary",
    "consumer_staples",
    "industrials",
    "utilities",
    "materials",
)

#: (input, expected). The expected side is the rule, not a reading of the body.
_CASES: tuple[tuple[object, str], ...] = (
    ("", ""),
    ("   ", ""),
    ("Technology", "technology"),
    ("technology", "technology"),
    ("Information Technology", "technology"),
    ("tech", "technology"),
    ("financials", "financial_services"),
    ("Financial", "financial_services"),
    ("communication services", "communication_services"),
    ("telecom", "communication_services"),
    ("health care", "healthcare"),
    ("Health Care", "healthcare"),
    ("consumer discretionary", "consumer_discretionary"),
    ("consumer staples", "consumer_staples"),
    ("Electronic Computers", "technology"),
    ("Oil & Gas", "energy"),
    ("an unrecognised sector", "an unrecognised sector"),
    ("  Mixed Case Unknown  ", "mixed case unknown"),
)


def _ensures_normalize(args, kwargs, result) -> bool:
    raw = args[0]
    if not isinstance(result, str):
        return False
    # 1. Empty or blank input yields the empty string -- never a sector name.
    if raw is None or not str(raw).strip():
        return result == ""
    # 2. Every answer is lowercase, and never carries the input's surrounding space.
    if result != result.lower() or result != result.strip():
        return False
    # 3. A standards name maps to itself (idempotent on its own output).
    if result in STANDARD:
        return True
    # 4. Otherwise the answer IS the lowercased, stripped original -- the "no match" rule.
    return result == str(raw).strip().lower()


NORMALIZE_CONTRACT = Contract(
    name="normalize_sector",
    requires=None,
    ensures=_ensures_normalize,
    # `Contract.cases` are the *arguments* to the function; the expected side lives in
    # _CASES and is checked by the test below, which is where the rule is asserted.
    cases=tuple((raw,) for raw, _expected in _CASES),
)


def test_the_sector_contract_holds():
    n = NORMALIZE_CONTRACT.check(normalize_sector)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_the_expected_side_of_every_case_is_satisfied():
    """The case table is the rule, so check the answers against it directly.

    `ensures` alone would accept the lowercased-original answer for a GICS alias, which
    is exactly the regression this file exists to catch.
    """
    for raw, expected in _CASES:
        assert normalize_sector(raw) == expected, f"{raw!r}"


def test_every_answer_is_a_standards_name_or_the_lowercased_input():
    """The property a downstream consumer depends on."""
    for raw in ("Oil & Gas", "SOFTWARE", "  Financials  ", "something odd", ""):
        got = normalize_sector(raw)
        assert got in STANDARD or got == str(raw).strip().lower(), (raw, got)


def test_every_keyword_resolves_to_a_standards_name():
    """The keyword table may only map into the vocabulary the docstring publishes."""
    for keyword, sector in _KEYWORD_TO_SECTOR:
        assert sector in STANDARD, f"keyword {keyword!r} maps to non-standard {sector!r}"
        assert normalize_sector(f"prefix {keyword} suffix") == sector, keyword


def test_the_contract_refuses_two_broken_bodies():
    def no_normalisation(raw_sector: str) -> str:
        """Returns the input verbatim: mixed case and padding leak through."""
        return raw_sector

    def matches_on_raw_case(raw_sector: str) -> str:
        """Forgets to lowercase before the keyword match: 'OIL' stops matching."""
        if not raw_sector:
            return ""
        for keyword, sector in _KEYWORD_TO_SECTOR:
            if keyword in raw_sector:
                return sector
        return raw_sector

    for broken in (no_normalisation, matches_on_raw_case):
        try:
            NORMALIZE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(normalize_sector, NORMALIZE_CONTRACT)
    assert wrapped("Oil & Gas") == "energy"
    assert wrapped("") == ""
    assert getattr(wrapped, "__wrapped__", None) is normalize_sector


def test_no_keyword_row_is_shadowed_by_an_earlier_one():
    """R233's guard: the table is first-match-wins, so a specific row must come first.

    Measured when this was written: exactly one of 74 rows was unreachable --
    `("gas util", "utilities")` sat AFTER `("gas", "energy")`, and every label the
    former could match ("Gas Utilities") also contains the latter. So the utilities
    row never fired and GICS "Gas Utilities" resolved to `energy`.

    This guard is the general form of that defect: for each row, ask the function
    about a string containing ONLY that row's keyword and check it answers with that
    row's sector. A row that fails is shadowed.
    """
    shadowed = [
        (keyword, sector, normalize_sector(f"zz {keyword} zz"))
        for keyword, sector in _KEYWORD_TO_SECTOR
        if normalize_sector(f"zz {keyword} zz") != sector
    ]
    assert shadowed == [], (
        "keyword rows unreachable because an earlier row matches first: "
        + ", ".join(f"{k!r} wants {s!r} but got {g!r}" for k, s, g in shadowed)
    )


def test_gas_utilities_is_a_utility_not_energy():
    """The one label the shadowing broke, named so a reorder cannot quietly undo it."""
    assert normalize_sector("Gas Utilities") == "utilities"
    assert normalize_sector("Gas Utility") == "utilities"
    # ...while the energy cases that share the word "gas" still resolve to energy.
    assert normalize_sector("Natural Gas") == "energy"
    assert normalize_sector("Oil & Gas") == "energy"
    assert normalize_sector("gas") == "energy"
