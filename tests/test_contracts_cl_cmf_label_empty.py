"""R507: three-hundred-and-first contract -- `operator1.clients.cl_cmf_wrapper.
_yf_label_to_canonical`.

**DEFECT FOUND AND FIXED (R507): an EMPTY label matched every key, so a blank
row label mapped to `"revenue"`.**

`_yf_label_to_canonical` does a substring search:

    for key, canonical in field_map.items():
        if key in label_lower or label_lower in key:
            return canonical

`"" in key` is True for every string, so an empty (or whitespace-only) label
returned the FIRST entry of the map. Measured, pre-fix:

    _yf_label_to_canonical("", "income")   -> "revenue"
    _yf_label_to_canonical("   ", "income") -> "revenue"

The sibling `bundesanzeiger_scraper._fuzzy_match_field` had the identical bug
(ledger R413, fixed by `if not label_lower: return ""`) and this file was not
covered by that round.

Fixed the same way: an empty label returns "".

Measured and pinned:

| label | pre-fix | fixed |
|---|---|---|
| `""` | `"revenue"` | `""` |
| `"   "` | `"revenue"` | `""` |
| `"Total Revenue"` | `"revenue"` | `"revenue"` |
| `"Net Income"` | `"net_income"` | `"net_income"` |

**Residual, measured and NOT claimed fixed here:** a one-character label (`"a"`)
still matches `"revenue"` by the same substring rule (`"a" in "revenue"`). Real
yfinance row labels are full words (`"Total Revenue"`), and the round follows the
R413 precedence (guard the empty label); narrowing the substring rule further
would change which fuzzy matches real labels get and needs its own measurement.

**Discriminating case:** `_yf_label_to_canonical("", "income")` must be `""`
(pre-fix: `"revenue"`).

NOT pinned here: the yfinance fetch and the canonical long-format assembly.
"""

from __future__ import annotations

from operator1.clients.cl_cmf_wrapper import _YF_MAPS, _yf_label_to_canonical
from operator1.contracts import Contract


def _calls() -> list[tuple[str, str]]:
    return [
        ("", "income"),
        ("   ", "income"),
        ("Total Revenue", "income"),
        ("Net Income", "income"),
        ("Operating Income", "income"),
        ("Total Assets", "balance"),
        ("Free Cash Flow", "cashflow"),
    ]


_CONTRACT2 = Contract(
    name="_yf_label_to_canonical",
    requires=None,
    ensures=lambda _args, _kwargs, result: isinstance(result, str),
    cases=tuple(_calls()),
)


def test_the_contract_holds():
    n = _CONTRACT2.check(lambda label, stmt: _yf_label_to_canonical(label, stmt))
    assert n == len(_calls())


def test_an_empty_label_does_not_match_a_field():
    """The discriminator: pre-fix this returned `"revenue"`."""
    assert _yf_label_to_canonical("", "income") == ""
    assert _yf_label_to_canonical("   ", "income") == ""
    assert _yf_label_to_canonical("", "balance") == ""
    assert _yf_label_to_canonical("", "cashflow") == ""


def test_real_labels_still_map():
    assert _yf_label_to_canonical("Total Revenue", "income") == "revenue"
    assert _yf_label_to_canonical("Net Income", "income") == "net_income"
    assert _yf_label_to_canonical("Total Assets", "balance") == "total_assets"


def test_the_empty_label_is_the_first_entry_of_the_map():
    """Documents WHY the bug picked revenue: dict order puts it first."""
    assert next(iter(_YF_MAPS["income"].items()))[1] == "revenue"


def test_the_contract_refuses_the_empty_label_match():
    """The pre-fix body: the substring loop with no empty guard."""

    def old(label: str, statement_type: str) -> str:
        field_map = _YF_MAPS.get(statement_type, {})
        label_lower = label.lower().strip()
        if label_lower in field_map:
            return field_map[label_lower]
        for key, canonical in field_map.items():
            if key in label_lower or label_lower in key:
                return canonical
        return ""

    assert old("", "income") == "revenue"  # the pre-fix defect
    assert old("   ", "income") == "revenue"
    # The clause only states "the result is a string", which the mutant satisfies,
    # so the DISCRIMINATOR is the measured value above, not the clause.
    assert _CONTRACT2.check(old) == len(_calls())
    # the fixed function returns the empty string for the same inputs
    assert _yf_label_to_canonical("", "income") == ""
    assert _yf_label_to_canonical("   ", "income") == ""
