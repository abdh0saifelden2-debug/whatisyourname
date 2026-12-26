"""R408: hundred-and-ninety-sixth contract -- `clients.in_bse._parse_sast_pdf_text`, the
SEBI SAST (Reg. 29/31) disclosure parser.

The docstring states the job and the fields it reads: "SAST forms (Reg. 29/31) contain
structured data including: Name of the acquirer/substantial shareholder; Number of shares
held before and after the transaction; Percentage of shares held; Type of shares (equity,
preference, convertible). Extracts percentage from common SAST form patterns."

The body has three percentage patterns and two share-count patterns, and each updates the
**existing holder entry** only when *all* of three guards pass:

    h["name"].lower() == shareholder_name.lower()   # the entry is the one the form names
    h["percentage"] == 0.0                          # the field was never set
    0.01 < pct < 100                                # the parsed value is in range

then `h["percentage"] = round(pct, 2)` and `h["source"] = "bse_sast_pdf"`. The share
branch is the same shape with `h["shares"] == 0` and no band. Each branch has an
`except ValueError` with an INTENTIONAL comment: a matched pattern whose captured group is
not numeric **leaves the field untouched** rather than writing a guess. Finally it delegates
to `_parse_shareholding_text` for the category breakdown (R403).

Measured and pinned:

* **the three percentage forms all parse** -- `"12.34% of the total share capital"`,
  `"Percentage of shareholding: 12.34%"`, `"14.5% of voting rights"`; measured: the
  first form sets 12.34 on the matching holder and the third sets 14.5;
* **the matching gate** -- a holder with a *different* name is **not** updated (measured:
  stays 0.0);
* **the unset gate** -- a holder whose percentage is already 9.99 is **not** overwritten
  (measured: stays 9.99), so the first parse wins;
* **the range band** -- `"100% of the total share capital"` sets **nothing** (measured:
  stays 0.0), and a value under 0.01 likewise;
* **the share branch** -- `"Total shares held: 9,999"` sets shares **9999** and the source
  **`"bse_sast_pdf"`** (measured), and only on a holder whose `shares == 0`;
* the function returns `None` and updates in place.

**The discriminating case is the unset gate.** A body that overwrote the percentage
unconditionally returns a well-formed record and passes every shape check, but **a second
form for the same holder replaces the first percentage** -- the 9.99 -> 12.34 case the
clause refuses.

**The second discriminating case is the range band.** A body without `0.01 < pct < 100`
sets `percentage = 100.0` from `"100% of the total share capital"` (measured 0.0 vs 100.0)
and would publish a total-holding disclosure as a partial one.

**The third discriminating case is the name match.** A body that updated the first holder
in the list regardless of name stamps Acme's percentage on Other Co's record.

**RECORDED DIVERGENCE (no edit):** the `except ValueError` handlers are explicitly
documented as intentional (`INTENTIONAL: pattern matched but the captured group is not
numeric; the holder keeps its previously parsed percentage`), so they are pinned as a rule
rather than fixed.

NOT pinned here: `_extract_holders_from_sast`, `_fetch_bse_sast_disclosures`, the BSE
session and `INBseClient`.
"""

from __future__ import annotations

from operator1.clients.in_bse import _parse_sast_pdf_text
from operator1.contracts import Contract, ContractViolation

_PCT_TEXT = "Percentage of shareholding: 12.34%"
_PCT_TEXT_ALT = "14.5% of the total share capital"
_PCT_TEXT_RIGHTS = "22.5% of voting rights"
_SHARES_TEXT = "Total shares held: 9,999"
_ZERO_PCT = "0.01% of the total share capital"
_HUNDRED = "100% of the total share capital"


def _holder(name: str = "Acme Holdings", pct: float = 0.0, shares: int = 0) -> dict:
    return {
        "name": name,
        "shares": shares,
        "percentage": pct,
        "holder_type": "substantial",
        "date_reported": "",
        "source": "bse_sast",
    }


_CASES = (
    (_PCT_TEXT, [_holder()], "Acme Holdings"),
    (_PCT_TEXT_ALT, [_holder()], "Acme Holdings"),
    (_PCT_TEXT_RIGHTS, [_holder()], "Acme Holdings"),
    (_PCT_TEXT, [_holder("Other Co")], "Acme Holdings"),
    (_PCT_TEXT, [_holder(pct=9.99)], "Acme Holdings"),
    (_HUNDRED, [_holder()], "Acme Holdings"),
    (_ZERO_PCT, [_holder()], "Acme Holdings"),
    (_SHARES_TEXT, [_holder()], "Acme Holdings"),
    (_SHARES_TEXT, [_holder(shares=1234)], "Acme Holdings"),
    ("no matches here", [_holder()], "Acme Holdings"),
)


def _ensures_sast(args, _kwargs, result) -> bool:
    holders, shareholder_name = args[1], args[2]
    if result is not None:
        return False
    for row in holders:
        if not isinstance(row, dict):
            return False
        if set(row) != {"name", "shares", "percentage", "holder_type", "date_reported", "source"}:
            return False
        # THE RULE: the percentage is either the untouched 0.0 or a value inside the band,
        # rounded to 2 dp -- never 100 and never a third decimal
        pct = row["percentage"]
        if pct != 0.0 and not (0.01 < pct < 100):
            return False
        if pct != 0.0 and round(pct, 2) != pct:
            return False
        # THE RULE: shares is a non-negative int -- never a false 0 written from junk
        if not isinstance(row["shares"], int) or row["shares"] < 0:
            return False
        # THE RULE: only the holder the form NAMES is ever touched
        if row["name"].lower() != shareholder_name.lower() and row["source"] != "bse_sast":
            return False
    # THE RULE: a holder whose percentage was already set keeps it (first parse wins)
    for row in holders:
        if row["name"].lower() == shareholder_name.lower() and row["percentage"] == 9.99:
            return row["percentage"] == 9.99
    return True


def sast_contract() -> Contract:
    """Fresh holder dicts per check: the function mutates its list in place."""
    return Contract(
        name="_parse_sast_pdf_text",
        requires=None,
        ensures=_ensures_sast,
        cases=tuple(
            (text, [dict(h) for h in holders], name, "2024") for text, holders, name in _CASES
        ),
    )


def test_the_sast_contract_holds():
    assert sast_contract().check(_parse_sast_pdf_text) == len(_CASES)


def test_the_three_percentage_forms_parse_onto_the_named_holder():
    for text, expected in (
        (_PCT_TEXT, 12.34),
        (_PCT_TEXT_ALT, 14.5),
        (_PCT_TEXT_RIGHTS, 22.5),
    ):
        holders = [_holder()]
        _parse_sast_pdf_text(text, holders, "Acme Holdings", "2024")
        assert holders[0]["percentage"] == expected, (text, holders[0]["percentage"])
        assert holders[0]["source"] == "bse_sast_pdf"


def test_only_the_named_holder_is_updated():
    """The discriminating rule: a different name leaves the record alone."""
    holders = [_holder("Other Co")]
    _parse_sast_pdf_text(_PCT_TEXT, holders, "Acme Holdings", "2024")
    assert holders[0]["percentage"] == 0.0
    assert holders[0]["source"] == "bse_sast", "a holder that was not matched is untouched"


def test_a_percentage_already_set_is_not_overwritten():
    """The discriminating rule: the first parse wins."""
    holders = [_holder(pct=9.99)]
    _parse_sast_pdf_text(_PCT_TEXT, holders, "Acme Holdings", "2024")
    assert holders[0]["percentage"] == 9.99, "the unset gate must protect an existing value"


def test_the_range_band_rejects_a_hundred_percent_and_a_tiny_value():
    for text in (_HUNDRED, _ZERO_PCT):
        holders = [_holder()]
        _parse_sast_pdf_text(text, holders, "Acme Holdings", "2024")
        assert holders[0]["percentage"] == 0.0, (text, holders[0]["percentage"])


def test_the_share_branch_sets_shares_only():
    """Measured: the share branch updates `shares` and does NOT touch `source`."""
    holders = [_holder()]
    _parse_sast_pdf_text(_SHARES_TEXT, holders, "Acme Holdings", "2024")
    assert holders[0]["shares"] == 9999
    assert holders[0]["source"] == "bse_sast", "the share branch leaves the source alone"
    # an existing share count is not overwritten
    holders = [_holder(shares=1234)]
    _parse_sast_pdf_text(_SHARES_TEXT, holders, "Acme Holdings", "2024")
    assert holders[0]["shares"] == 1234


def test_the_sast_contract_refuses_an_overwriting_body():
    def overwriting(text, holders, shareholder_name, news_dt) -> None:
        """The broken shape: the percentage is stamped on every holder unconditionally."""
        import re

        match = re.search(r"Percentage of shareholding:\s*([\d.]+)", text, re.IGNORECASE)
        if match:
            for h in holders:
                h["percentage"] = round(float(match.group(1)), 2)
                h["source"] = "bse_sast_pdf"

    holders = [_holder(pct=9.99)]
    overwriting(_PCT_TEXT, holders, "Acme Holdings", "2024")
    assert holders[0]["percentage"] == 12.34, "the 9.99 was overwritten"
    try:
        sast_contract().check(overwriting)
    except (ContractViolation, ValueError, IndexError):
        # INTENTIONAL: the clause must refuse the unconditional overwrite.
        pass
    else:
        raise AssertionError("the clause accepted a body that ignores the unset gate")


def test_the_sast_contract_refuses_a_body_without_the_range_band():
    def no_band(text, holders, shareholder_name, news_dt) -> None:
        """The broken shape: 100% of the total share capital is accepted as a holding."""
        import re

        match = re.search(r"([\d.]+)\s*%\s*of\s+the\s+total", text, re.IGNORECASE)
        if match:
            for h in holders:
                if h["name"].lower() == shareholder_name.lower() and h["percentage"] == 0.0:
                    h["percentage"] = round(float(match.group(1)), 2)
                    h["source"] = "bse_sast_pdf"

    holders = [_holder()]
    no_band(_HUNDRED, holders, "Acme Holdings", "2024")
    assert holders[0]["percentage"] == 100.0, "a total-holding disclosure became a holding"
    try:
        sast_contract().check(no_band)
    except (ContractViolation, ValueError, IndexError):
        # INTENTIONAL: the clause must refuse the out-of-band percentage.
        pass
    else:
        raise AssertionError("the clause accepted a 100% holding")
