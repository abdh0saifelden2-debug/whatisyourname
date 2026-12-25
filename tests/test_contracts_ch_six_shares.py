"""R378: hundred-and-fortieth-third contract -- `ch_six._parse_shares_outstanding`, the
four-pattern SIX capital-action parser and its case-sensitivity.

The docstring states the job: "Extract shares outstanding from a SIX capital action
notice." The body lists four patterns (English + German), a `re.search` **without** an
IGNORECASE flag (the German/anchor branches carry their own `[Aa]`/`[Nn]` brackets), the
digit-cleaning (`replace(",", "").replace(".", "").replace(" ", "")`) and an explicit
`None` when nothing matches -- with the INTENTIONAL comment on the ValueError fall-through.

Measured and pinned:

* **the four documented shapes**:
  - `outstanding shares: 1234567` -> **1234567**, and `ausstehende Aktien: 500` -> 500;
  - `shares: 12` -> 12;
  - `Anzahl der Aktien: 42` -> **42** (the `[Aa]nzahl[^:]*:` branch);
  - `new number of shares: 88` -> **88** (the `[Nn]ew number[^:]*` branch);
* **separators are stripped**: `outstanding shares: 1,234,567` -> **1234567** and
  `1.2.3`-style cleaning leaves the digits;
* **the search is case-SENSITIVE beyond the bracketed letters** (no `re.IGNORECASE`):
  `OUTSTANDING SHARES: 999` -> **None**, and `Shares: 12` -> **None** while
  `shares: 12` -> **12** (measured: `Outstanding shares: 12` DOES parse, but via the SECOND
  pattern matching the `shares: 12` substring, not the first);
* **a bare `shares: 7` (single digit) -> None** -- the `shares:` and later patterns require
  at least two digits (`\\d[\\d,. ]*\\d`), while the first pattern allows one;
* **no match and `""` -> None**.

**The discriminating case is the `Anzahl`/`new number` branch.** A body with only the two
English `outstanding`/`shares:` patterns still returns a number for the English notices and
would answer **None** for every German capital-action notice -- and those are the Swiss
market's own filings. The clause pins the German shapes.

NOT pinned here: `_fqs_search`, `_get_valor_id`, `_six_search_notices` and the live HTTP
fetchers.
"""

from __future__ import annotations

import re

from operator1.clients.ch_six import _parse_shares_outstanding
from operator1.contracts import Contract, ContractViolation

_PATTERNS = (
    r"(?:ou?tstanding|ausstehende)\s+(?:shares|Aktien):\s*(\d[\d,. ]*)",
    r"shares:\s*(\d[\d,. ]*\d)",
    r"[Aa]nzahl[^:]*:\s*(\d[\d,. ]*\d)",
    r"[Nn]ew\s+number[^:]*:\s*(\d[\d,. ]*\d)",
)


def _ensures_shares(args, _kwargs, result) -> bool:
    text = args[0]
    if result is not None and not isinstance(result, int):
        return False
    # THE RULE: the four patterns in order, WITHOUT re.IGNORECASE, int() or None
    for pattern in _PATTERNS:
        match = re.search(pattern, text)
        if match:
            raw = match.group(1).replace(",", "").replace(".", "").replace(" ", "").strip()
            try:
                return result == int(raw)
            except ValueError:
                return False
    return result is None


_TEXTS = (
    "Outstanding shares: 1,234,567",
    "outstanding shares: 1234567",
    "Shares: 12",
    "shares: 7",
    "Anzahl der Aktien: 42",
    "new number of shares: 88",
    "ausstehende Aktien: 500",
    "OUTSTANDING SHARES: 999",
    "no number",
    "",
)

SHARES_CONTRACT = Contract(
    name="_parse_shares_outstanding",
    requires=None,
    ensures=_ensures_shares,
    cases=tuple((t,) for t in _TEXTS),
)


def test_the_shares_contract_holds():
    assert SHARES_CONTRACT.check(_parse_shares_outstanding) == len(_TEXTS)


def test_the_english_shapes_are_parsed_and_cleaned():
    assert _parse_shares_outstanding("Outstanding shares: 1,234,567") == 1234567
    assert _parse_shares_outstanding("outstanding shares: 1234567") == 1234567
    assert _parse_shares_outstanding("shares: 12") == 12
    assert _parse_shares_outstanding("Shares: 12") is None, "the patterns are case-sensitive"
    assert _parse_shares_outstanding("Outstanding shares: 12") == 12  # the `shares:` substring


def test_the_german_shapes_are_parsed():
    """The discriminating rule: the Swiss market's own notices."""
    assert _parse_shares_outstanding("Anzahl der Aktien: 42") == 42
    assert _parse_shares_outstanding("ausstehende Aktien: 500") == 500
    assert _parse_shares_outstanding("new number of shares: 88") == 88


def test_the_search_is_case_sensitive_beyond_the_bracketed_letters():
    assert _parse_shares_outstanding("OUTSTANDING SHARES: 999") is None


def test_a_single_digit_shares_value_is_not_matched_by_the_later_patterns():
    assert _parse_shares_outstanding("shares: 7") is None
    assert _parse_shares_outstanding("no number") is None
    assert _parse_shares_outstanding("") is None


def test_the_contract_refuses_a_body_without_the_german_branches():
    def english_only(text: str) -> int | None:
        """The pre-contract shortcut: only the two English patterns."""
        for pattern in _PATTERNS[:2]:
            match = re.search(pattern, text)
            if match:
                raw = match.group(1).replace(",", "").replace(".", "").replace(" ", "").strip()
                return int(raw)
        return None

    german = "Anzahl der Aktien: 42"
    assert english_only(german) is None
    assert _parse_shares_outstanding(german) == 42
    try:
        SHARES_CONTRACT.check(english_only)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the German-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that cannot parse a German notice")
    assert not _ensures_shares((german,), {}, english_only(german)), (
        "the clause accepted None for a German capital-action notice"
    )
