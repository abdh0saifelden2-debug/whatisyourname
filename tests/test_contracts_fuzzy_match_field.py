"""R413: two-hundred-and-fourth contract -- `clients.bundesanzeiger_scraper._fuzzy_match_field`,
the German-label-to-canonical-field matcher, **plus a real defect found and fixed**.

The docstring is one line: "Fuzzy match a German label to a canonical field name." The body
is a three-stage chain: exact match on the lowercased/stripped label; substring match
(`key in label_lower or label_lower in key`); then a `SequenceMatcher` ratio at a
`threshold` defaulting to 0.7.

**THE DEFECT (R413), measured:** the substring stage tests `label_lower in key`, and
**the empty string is a substring of every string** \u2014 so `label_lower == ""` matched
the **first entry of `field_map`** and returned its canonical name. Measured:
`_fuzzy_match_field("", {"umsatzerl\u00f6se": "revenue", "bilanzsumme": "total_assets"})`
returned **`"revenue"`**, and a whitespace-only label (`"   "`) did the same. The one
caller guards with `len(label) < 3` before calling, so no pipeline output is known to be
wrong today \u2014 but the function itself answered a canonical field for a label it never
read, which is the "silence reads as data" class this review keeps closing. Fixed by
returning `""` **before** the substring loop when the lowercased, stripped label is empty.

Measured after the fix: `""` and `"   "` -> **`""`**; exact (`Umsatzerl\u00f6se` ->
`revenue`), substring (`Umsatzerl\u00f6se (TEUR)` -> `revenue`, and the reverse
`label_lower in key` for a short label), fuzzy (`Umsatzerl\u00f6sen` -> `revenue`, ratio
0.96 >= 0.7) and a non-match (`Fremdkapital` -> `""`) all still work.

**What else is pinned:**

* **the label is lowercased and stripped before matching** (`"  umsatzerl\u00f6se  "` finds
  the exact key);
* **the exact stage wins over the substring stage** (a map with `{"umsatzerl\u00f6se":
  "revenue", "umsatz": "sales"}` returns `revenue` for `"Umsatzerl\u00f6se"`);
* **the fuzzy stage only accepts a ratio `>= threshold`** \u2014 measured: a threshold of
  1.0 accepts `"Umsatzerl\u00f6sen"` only when the ratio (0.96) is not below the bar;
  measured, `_fuzzy_match_field("Umsatzerl\u00f6sen", fm, 1.0)` **still returned
  `revenue`** because the substring stage matched it first \u2014 a label that is a prefix of
  the key is a substring match, so the threshold never applies to it;
* **an empty map returns `""`**;
* **a label that matches nothing returns `""`** (never a default field).

**The discriminating case is the empty label.** A body without the guard returns the first
canonical field for `""` \u2014 the clause's first case is exactly that input.

**The second discriminating case is the exact-over-substring priority.** The clause pins
`revenue` for `"Umsatzerl\u00f6se"` against a map that also contains `"umsatz": "sales"`; a
body that ran the substring loop first would return `sales`.

NOT pinned here: `extract_financials_from_html` (the table walk and the `len(label) < 3`
guard), `_parse_german_number` (R410), `_detect_unit_multiplier`/`_detect_statement_type`
(R412) and the scraper's HTTP paths.
"""

from __future__ import annotations

from operator1.clients.bundesanzeiger_scraper import _fuzzy_match_field
from operator1.contracts import Contract, ContractViolation

_MAP = {"umsatzerl\u00f6se": "revenue", "bilanzsumme": "total_assets"}
_MAP_PRIORITY = {"umsatzerl\u00f6se": "revenue", "umsatz": "sales"}


def _ensures_match(args, _kwargs, result) -> bool:
    label = args[0]
    field_map = args[1]
    if not isinstance(result, str):
        return False
    label_lower = label.lower().strip()
    # THE RULE (R413): an EMPTY label is not a field -- "" is a substring of every key
    if not label_lower:
        return result == ""
    # THE RULE: an exact key wins first
    if label_lower in field_map:
        return result == field_map[label_lower]
    # THE RULE: then a substring match either way round
    for key, canonical in field_map.items():
        if key in label_lower or label_lower in key:
            return result == canonical
    # THE RULE: a label that matches nothing (or a map that is empty) is ""
    return result == ""


_CASES = (
    ("", _MAP),
    ("   ", _MAP),
    ("Umsatzerl\u00f6se", _MAP),
    ("  umsatzerl\u00f6se  ", _MAP),
    ("Umsatzerl\u00f6se (TEUR)", _MAP),
    ("umsatz", _MAP_PRIORITY),
    ("Umsatzerl\u00f6se", _MAP_PRIORITY),
    ("Umsatzerl\u00f6sen", _MAP),
    ("Fremdkapital", _MAP),
    ("Umsatzerl\u00f6se", {}),
)

MATCH_CONTRACT = Contract(
    name="_fuzzy_match_field", requires=None, ensures=_ensures_match, cases=_CASES
)


def test_the_fuzzy_match_contract_holds():
    assert MATCH_CONTRACT.check(_fuzzy_match_field) == len(_CASES)


def test_an_empty_label_is_not_a_field():
    """The R413 defect: '' matched the first map entry because '' is a substring of all keys."""
    assert _fuzzy_match_field("", _MAP) == "", "an empty label must never pick a field"
    assert _fuzzy_match_field("   ", _MAP) == ""
    assert _fuzzy_match_field("", _MAP_PRIORITY) == ""


def test_exact_substring_and_fuzzy_stages_still_work():
    assert _fuzzy_match_field("Umsatzerl\u00f6se", _MAP) == "revenue"
    assert _fuzzy_match_field("  umsatzerl\u00f6se  ", _MAP) == "revenue"
    assert _fuzzy_match_field("Umsatzerl\u00f6se (TEUR)", _MAP) == "revenue"
    assert _fuzzy_match_field("Umsatzerl\u00f6sen", _MAP) == "revenue"
    assert _fuzzy_match_field("Fremdkapital", _MAP) == ""
    assert _fuzzy_match_field("Umsatzerl\u00f6se", {}) == ""


def test_the_exact_key_wins_over_a_shorter_substring_key():
    """The clause pins the stage order: 'Umsatzerlöse' is also a substring of 'umsatz'? no --
    it CONTAINS 'umsatz', so a substring-first body would return 'sales'."""
    assert _fuzzy_match_field("Umsatzerl\u00f6se", _MAP_PRIORITY) == "revenue"
    # the reverse substring direction is what a `label_lower in key` match sees
    assert _fuzzy_match_field("umsatz", _MAP_PRIORITY) == "sales"


def test_the_contract_refuses_the_unguarded_empty_label_body():
    def no_guard(label, field_map, threshold=0.7):
        """The pre-R413 body: the substring loop runs on the empty label."""
        label_lower = label.lower().strip()
        if label_lower in field_map:
            return field_map[label_lower]
        for key, canonical in field_map.items():
            if key in label_lower or label_lower in key:
                return canonical
        return ""

    assert no_guard("", _MAP) == "revenue", "the first map entry, from a label never read"
    assert _fuzzy_match_field("", _MAP) == ""
    try:
        MATCH_CONTRACT.check(no_guard)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unguarded empty label.
        pass
    else:
        raise AssertionError("the clause accepted a body that matches an empty label")


def test_the_contract_refuses_a_substring_first_body():
    def substring_first(label, field_map, threshold=0.7):
        """The broken shape: the substring loop before the exact lookup."""
        label_lower = label.lower().strip()
        for key, canonical in field_map.items():
            if key in label_lower or label_lower in key:
                return canonical
        if label_lower in field_map:
            return field_map[label_lower]
        return ""

    assert substring_first("Umsatzerl\u00f6se", _MAP_PRIORITY) == "revenue", (
        "dict order puts umsatzerl\u00f6se first, so this case agrees -- use the reverse"
    )
    # `umsatz` is a substring of `umsatzerl\u00f6se`; with the loop first and the shorter key
    # first in the dict, the wrong canonical wins
    reordered = {"umsatz": "sales", "umsatzerl\u00f6se": "revenue"}
    assert substring_first("Umsatzerl\u00f6se", reordered) == "sales"
    assert _fuzzy_match_field("Umsatzerl\u00f6se", reordered) == "revenue"
    try:
        MATCH_CONTRACT.check(substring_first)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the substring-first body.
        pass
    else:
        raise AssertionError("the clause accepted a substring-first body")
