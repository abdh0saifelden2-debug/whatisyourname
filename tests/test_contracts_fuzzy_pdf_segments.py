"""R384: hundred-and-forty-ninth contract -- `fuzzy_pdf_parser._parse_segment_descriptions`,
the Ind AS 108 / IFRS 8 lettered-segment parser and its two length guards.

The docstring states the format it parses, with the four examples:

    "Parse Ind AS 108 / IFRS 8 lettered segment descriptions. Handles the common format
    found in Indian and IFRS filings:
        a) The Oil to Chemicals segment includes refining, petrochemicals...
        b) The Oil and Gas segment includes exploration, development...
        c) The Retail segment includes consumer retail and range of...
        d) The Digital Services segment includes provision of...
    Also handles numbered variants (1., 2., i., ii.) and bullet points."

Measured and pinned:

* **the docstring's own four-item block** parses to
  `{Oil to Chemicals: refining, petrochemicals and polymers; Oil and Gas: exploration,
  development and production; Retail: consumer retail and range of products; Digital
  Services: provision of digital services}`;
* **a numbered variant** (`"1. The Retail segment comprises ..."`) also parses (the
  `\\d+[\\.)]` branch of the marker alternation);
* **the two length guards hold**: a Name shorter than 2 chars or a description shorter
  than 10 chars is dropped (`a) The X segment includes ab.` -> `{}`, because 'X' is
  length 1 AND 'ab' is length 2);
* **the footer cut works**: a description containing `Registered Office` keeps only the
  text before it (`... stores and outlets.` -> **stores and outlets**);
* **no match -> `{}`**;
* the parser is case-insensitive and DOTALL, and the description ends at the next item
  marker or end-of-string.

**The discriminating case is the footer cut.** A body without the
`Registered Office|Corporate Communications|Telephone|Page N|CIN L|www.` split still
returns the segment name and a description and would carry a filing's **contact footer
into every segment description**, which then feeds the report's narrative. The clause pins
the cut.

NOT pinned here: `_parse_segment_subassets`, `_parse_sgx_segment_descriptions`,
`_parse_hkex_revenue_descriptions`, `_parse_segment_paragraphs` and the PDF extractors.
"""

from __future__ import annotations

import re

from operator1.clients.fuzzy_pdf_parser import _parse_segment_descriptions
from operator1.contracts import Contract, ContractViolation

_ITEM = (
    r"(?:^|\n)\s*"
    r"(?:[a-z]\)|[a-z]\.|\([a-z]\)|\([ivx]+\)|\d+[\.\)])\s*"
    r"(?:The\s+)?"
    r"(.+?)(?:\s+segment\b|\s+business\b)"
    r"\s+(?:includes?|comprises?|consists?\s+of|covers?|provides?|involves?)"
    r"\s+(.+?)(?=\n\s*(?:[a-z]\)|[a-z]\.|\([a-z]\)|\([ivx]+\)|\d+[\.\)])\s|\Z)"
)
_PATTERN = re.compile(_ITEM, re.IGNORECASE | re.DOTALL)
_FOOTER = (
    r"(?:Registered\s+Offic|Corporate\s+Communications|Telephone|"
    r"Page\s+\d+|CIN\s+L|www\.)"
)


def _ensures_descriptions(args, _kwargs, result) -> bool:
    text = args[0]
    if not isinstance(result, dict):
        return False
    expected: dict[str, str] = {}
    for match in _PATTERN.finditer(text):
        name = match.group(1).strip().rstrip(",.:;")
        desc = match.group(2).strip()
        # THE RULE: the footer cut, then the two length guards
        desc = re.split(_FOOTER, desc, maxsplit=1)[0].strip().rstrip(".,;")
        if len(name) >= 2 and len(desc) >= 10:
            expected[name] = desc
    return result == expected


_BLOCK = """a) The Oil to Chemicals segment includes refining, petrochemicals and polymers.
b) The Oil and Gas segment includes exploration, development and production.
c) The Retail segment includes consumer retail and range of products.
d) The Digital Services segment includes provision of digital services."""

CASES = (
    (_BLOCK,),
    ("1. The Retail segment comprises stores and outlets across the country.",),
    ("a) The X segment includes ab.",),
    ("nothing here at all",),
    ("a) The Retail segment includes stores and outlets. Registered Office: Mumbai",),
    ("",),
)

DESCRIPTIONS_CONTRACT = Contract(
    name="_parse_segment_descriptions",
    requires=None,
    ensures=_ensures_descriptions,
    cases=CASES,
)


def test_the_descriptions_contract_holds():
    assert DESCRIPTIONS_CONTRACT.check(_parse_segment_descriptions) == len(CASES)


def test_the_docstrings_four_item_block_parses():
    got = _parse_segment_descriptions(_BLOCK)
    assert got == {
        "Oil to Chemicals": "refining, petrochemicals and polymers",
        "Oil and Gas": "exploration, development and production",
        "Retail": "consumer retail and range of products",
        "Digital Services": "provision of digital services",
    }, got


def test_a_numbered_variant_also_parses():
    got = _parse_segment_descriptions(
        "1. The Retail segment comprises stores and outlets across the country."
    )
    assert got == {"Retail": "stores and outlets across the country"}, got


def test_the_two_length_guards_drop_a_too_short_name_or_description():
    assert _parse_segment_descriptions("a) The X segment includes ab.") == {}
    long_name_short_desc = "a) The Retail segment includes ab."
    assert _parse_segment_descriptions(long_name_short_desc) == {}, (
        "a description under 10 chars should be dropped"
    )


def test_the_footer_cut_keeps_only_the_text_before_the_contact_block():
    """The discriminating rule: a filing's contact footer must not enter the description."""
    got = _parse_segment_descriptions(
        "a) The Retail segment includes stores and outlets. Registered Office: Mumbai"
    )
    assert got == {"Retail": "stores and outlets"}, got


def test_no_match_is_an_empty_dict():
    assert _parse_segment_descriptions("nothing here at all") == {}
    assert _parse_segment_descriptions("") == {}


def test_the_contract_refuses_a_body_without_the_footer_cut():
    def no_footer_cut(text: str) -> dict[str, str]:
        """The pre-contract shortcut: the footer regex removed."""
        out: dict[str, str] = {}
        for match in _PATTERN.finditer(text):
            name = match.group(1).strip().rstrip(",.:;")
            desc = match.group(2).strip()
            if len(name) >= 2 and len(desc) >= 10:
                out[name] = desc
        return out

    text = "a) The Retail segment includes stores and outlets. Registered Office: Mumbai"
    broken = no_footer_cut(text)
    assert "Registered Office" in broken["Retail"], broken
    try:
        DESCRIPTIONS_CONTRACT.check(no_footer_cut)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the footer-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a description carrying the contact footer")
    assert not _ensures_descriptions((text,), {}, broken), (
        "the clause accepted a footer inside a segment description"
    )
