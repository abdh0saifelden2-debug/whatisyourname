"""R537: three-hundred-and-twenty-eighth contract -- the 5 US-GAAP concepts the Arelle path
resolves that `_USGAAP_MAP` was dropping.

Step 4 of `plans/arelle-us-xbrl-migration-plan.md` deletes the hand table
(`us_edgar._map_xbrl_concept`). Measured before deleting: the hand table is NOT a subset of
`canonical_translator._USGAAP_MAP`. `_map_concept`'s namespace-strip is
`key.endswith(short)` on the raw CamelCase spelling, so the lowercase hand-table keys
(`propertyplantandequipmentnet`, `commercialpaper`, ...) never matched the CamelCase QNames
Arelle emits -- `_map_concept("us-gaap:PropertyPlantAndEquipmentNet", _USGAAP_MAP)`
returned `""` while the hand table mapped it to `ppe_net`.

**A first measurement said 28 such concepts and was WRONG** -- it lowercased the probe, so
`endswith` matched the map's lowercase-tolerant fallback and hid the real gap. Re-measured
with the fixture's own CamelCase spellings the answer is **5**:

| QName | canonical |
|---|---|
| `us-gaap:SellingAndMarketingExpense` | `sga_expenses` |
| `us-gaap:LongTermDebtNoncurrent` | `long_term_debt` |
| `us-gaap:CommercialPaper` | `short_term_debt` |
| `us-gaap:PropertyPlantAndEquipmentNet` | `ppe_net` |
| `us-gaap:DepreciationDepletionAndAmortization` | `depreciation_amortization` |

Each spelling is read from the committed fixture's own `ix:nonFraction` qnames (not from
memory, clause 7). Measured effect on the fixture: qnames mapping **31 -> 36**, canonical
fields covered **29 -> 32 of 44**.

NOT pinned here: the remaining unmapped canonical fields (some genuinely absent from an
Apple 10-Q), and the deletion itself (Step 4 waits on the Step 3 diff on CI).
"""

from __future__ import annotations

import zipfile

import pytest

from operator1.clients.canonical_translator import (
    _USGAAP_MAP,
    CANONICAL_BALANCE,
    CANONICAL_CASHFLOW,
    CANONICAL_INCOME,
    _map_concept,
)

_UNIVERSE = set(CANONICAL_INCOME) | set(CANONICAL_BALANCE) | set(CANONICAL_CASHFLOW)

#: The port set: (QName, expected canonical field). Spelled exactly as the fixture has them.
_PORTED = (
    ("us-gaap:SellingAndMarketingExpense", "sga_expenses"),
    ("us-gaap:LongTermDebtNoncurrent", "long_term_debt"),
    ("us-gaap:CommercialPaper", "short_term_debt"),
    ("us-gaap:PropertyPlantAndEquipmentNet", "ppe_net"),
    ("us-gaap:DepreciationDepletionAndAmortization", "depreciation_amortization"),
)


@pytest.mark.parametrize(("qname", "canonical"), _PORTED)
def test_the_namespaced_qname_resolves(qname: str, canonical: str) -> None:
    assert _map_concept(qname, _USGAAP_MAP) == canonical


@pytest.mark.parametrize(("qname", "canonical"), _PORTED)
def test_the_bare_qname_resolves_too(qname: str, canonical: str) -> None:
    """SEC companyfacts uses the bare concept name; both forms must work."""
    assert _map_concept(qname.split(":", 1)[1], _USGAAP_MAP) == canonical


@pytest.mark.parametrize(("_qname", "canonical"), _PORTED)
def test_each_target_is_a_real_canonical_field(_qname: str, canonical: str) -> None:
    """A target outside the canonical universe is a phantom the translator would drop."""
    assert canonical in _UNIVERSE


def test_the_owed_hand_table_entries_are_still_unmapped() -> None:
    """The discriminator, and the honest remainder.

    After the port, the 5 above resolve in BOTH cases (the case-insensitive fallback finds
    the new key), so they can no longer discriminate. What still proves the gap is real is
    the OWED set: hand-table entries whose CamelCase spelling is in neither the fixture nor
    the map, so they stay unmapped and must NOT be invented (clause 7). `SalesRevenueNet`
    and `CostOfGoodsSold` are the documented examples.
    """
    assert _map_concept("us-gaap:salesrevenuenet", _USGAAP_MAP) == ""
    assert _map_concept("us-gaap:costofgoodssold", _USGAAP_MAP) == ""
    # and the ported five DO resolve case-insensitively now
    assert _map_concept("us-gaap:propertyplantandequipmentnet", _USGAAP_MAP) == "ppe_net"


def test_the_fixture_actually_contains_every_ported_qname() -> None:
    """The spellings come from the fixture, not from memory (clause 7)."""
    import pathlib
    import xml.etree.ElementTree as ET

    fixture = (
        pathlib.Path(__file__).resolve().parent / "fixtures" / "arelle" / "aapl-20260627-xbrl.zip"
    )
    with zipfile.ZipFile(fixture) as z:
        root = ET.fromstring(z.read("aapl-20260627.htm"))
    seen = set()
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1] in ("nonFraction", "nonNumeric"):
            name = elem.get("name") or ""
            if ":" in name:
                seen.add(name)
    for qname, _ in _PORTED:
        assert qname in seen, f"{qname} is not in the fixture -- its spelling was not sourced"


def test_the_three_phantom_hand_table_targets_stay_out_of_the_map() -> None:
    """Measured: these hand-table targets exist in NO canonical universe and have no alias.

    `translate_financials` drops them ("Dropped 2 unmapped concept(s) of 2 (100%)"), so the
    hand-table entries that produce them have been emitting nothing. They are not ported.
    """
    from operator1.clients.canonical_translator import _FIELD_ALIASES

    for phantom in ("operating_expenses", "shares_outstanding", "total_liabilities_and_equity"):
        assert phantom not in _UNIVERSE
        assert phantom not in _FIELD_ALIASES
        assert phantom not in set(_USGAAP_MAP.values())
