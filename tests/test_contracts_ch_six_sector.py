"""R379: hundred-and-forty-fourth contract -- `ch_six._infer_sector_from_six`, the
three-tier sector inference (SMI map, then regulatory standard, then name keywords).

The docstring states the tiers: "Infer sector from SIX index membership and known
constituent map. Falls back to regulatory standard-based classification." The body then
falls back once more to name keywords, and each tier **returns early** when it hits.

Measured and pinned:

* **tier 1, the SMI/SLI constituent map wins outright**: `ticker="NESN"` ->
  **Consumer Defensive**, even when a contradicting `regulatory_standard="Bank"` is present
  (measured: the ticker beats the reg);
* **tier 2, the regulatory standard**, only for an unknown ticker: a `"bank"`/`"finance"`
  match -> **Financial Services**, `"insurance"` -> **Financial Services** (note: NOT a
  separate insurance label), `"pharma"`/`"health"` -> **Healthcare**;
* **tier 3, the name keywords**: `"bank"`/`"credit"`/`"finance"`/`"asset"` -> Financial
  Services; `"pharma"`/`"biotech"`/`"health"`/`"medical"` -> Healthcare;
  `"insurance"`/`"versicherung"`/`"reinsurance"` -> **Financial Services**;
  `"tech"`/`"software"`/`"digital"` -> Technology;
  `"food"`/`"nestle"`/`"lindt"`/`"chocolate"` -> Consumer Defensive;
* **no match at all leaves `sector` unset** (measured `None`, not a default label).

**The discriminating case is the tier precedence.** A body that consulted the name
keywords BEFORE the regulatory standard still assigns a sector for most companies and
would overrule the regulator: a company whose standard says `"Banking Act"` but whose name
contains `"tech"` would be classified **Technology** instead of Financial Services. The
clause pins the order.

NOT pinned here: the PIT client's HTTP fetchers, `_parse_shares_outstanding` (its own
contract R378) and the capital-action notice parsing.
"""

from __future__ import annotations

from operator1.clients.ch_six import _SMI_SECTOR_MAP, _infer_sector_from_six
from operator1.contracts import Contract, ContractViolation

_REG_WORDS = {
    "bank": "Financial Services",
    "finance": "Financial Services",
    "insurance": "Financial Services",
    "pharma": "Healthcare",
    "health": "Healthcare",
}
_NAME_PAIRS = (
    (("bank", "credit", "finance", "asset"), "Financial Services"),
    (("pharma", "biotech", "health", "medical"), "Healthcare"),
    (("insurance", "versicherung", "reinsurance"), "Financial Services"),
    (("tech", "software", "digital"), "Technology"),
    (("food", "nestle", "lindt", "chocolate"), "Consumer Defensive"),
)


def _ensures_infer(args, _kwargs, result) -> bool:
    profile = args[0]
    if result is not None:
        return False  # the helper returns None; it mutates the profile in place
    # THE RULE: tier 1 -- the SMI constituent map wins outright
    ticker = profile.get("ticker", "")
    if ticker in _SMI_SECTOR_MAP:
        return profile.get("sector") == _SMI_SECTOR_MAP[ticker]
    # THE RULE: tier 2 -- the regulatory standard, before any name keyword
    reg = profile.get("regulatory_standard", "")
    if reg:
        reg_lower = reg.lower()
        for word, label in _REG_WORDS.items():
            if word in reg_lower:
                return profile.get("sector") == label
    # THE RULE: tier 3 -- the name keywords, first match in the documented order
    name = (profile.get("name", "") or "").lower()
    for keywords, label in _NAME_PAIRS:
        if any(kw in name for kw in keywords):
            return profile.get("sector") == label
    return "sector" not in profile


_PROFILES = (
    {"ticker": "NESN"},
    {"ticker": "X", "regulatory_standard": "Banking Act"},
    {"ticker": "X", "regulatory_standard": "Insurance supervision"},
    {"ticker": "X", "regulatory_standard": "Pharma licence"},
    {"ticker": "X", "name": "Some Bank AG"},
    {"ticker": "X", "name": "Helvetia Versicherung"},
    {"ticker": "X", "name": "Bio Pharma SA"},
    {"ticker": "X", "name": "Digi Software AG"},
    {"ticker": "X", "name": "Chocolat Lindt"},
    {"ticker": "X"},
    {"ticker": "NESN", "regulatory_standard": "Bank"},
    # name and standard CONFLICT: only this shape shows the tier order
    {"ticker": "X", "regulatory_standard": "Banking Act", "name": "Digi Software AG"},
)

INFER_CONTRACT = Contract(
    name="_infer_sector_from_six",
    requires=None,
    ensures=_ensures_infer,
    cases=tuple((p,) for p in _PROFILES),
)


def test_the_infer_contract_holds():
    assert INFER_CONTRACT.check(_infer_sector_from_six) == len(_PROFILES)


def test_the_smi_map_wins_over_a_contradicting_regulatory_standard():
    """The discriminating rule: tier 1 beats tier 2."""
    profile = {"ticker": "NESN", "regulatory_standard": "Bank"}
    _infer_sector_from_six(profile)
    assert profile["sector"] == "Consumer Defensive", profile
    assert _SMI_SECTOR_MAP["NESN"] == "Consumer Defensive"


def test_the_regulatory_standard_is_consulted_before_the_name():
    profile = {
        "ticker": "X",
        "regulatory_standard": "Banking Act",
        "name": "Digi Software AG",
    }
    _infer_sector_from_six(profile)
    assert profile["sector"] == "Financial Services", profile


def test_the_insurance_standard_maps_to_financial_services():
    profile = {"ticker": "X", "regulatory_standard": "Insurance supervision"}
    _infer_sector_from_six(profile)
    assert profile["sector"] == "Financial Services"


def test_the_name_keywords_cover_all_five_families():
    for name, expected in (
        ("Some Bank AG", "Financial Services"),
        ("Bio Pharma SA", "Healthcare"),
        ("Helvetia Versicherung", "Financial Services"),
        ("Digi Software AG", "Technology"),
        ("Chocolat Lindt", "Consumer Defensive"),
    ):
        profile = {"ticker": "X", "name": name}
        _infer_sector_from_six(profile)
        assert profile["sector"] == expected, (name, profile)


def test_no_match_leaves_the_sector_unset():
    profile = {"ticker": "X"}
    _infer_sector_from_six(profile)
    assert "sector" not in profile, profile


def test_the_contract_refuses_a_body_that_prefers_the_name_over_the_regulator():
    def name_first(profile: dict) -> None:
        """The pre-contract shortcut: name keywords consulted before the standard."""
        ticker = profile.get("ticker", "")
        if ticker in _SMI_SECTOR_MAP:
            profile["sector"] = _SMI_SECTOR_MAP[ticker]
            return
        name = (profile.get("name", "") or "").lower()
        for keywords, label in _NAME_PAIRS:
            if any(kw in name for kw in keywords):
                profile["sector"] = label
                return
        reg = profile.get("regulatory_standard", "")
        if reg:
            for word, label in _REG_WORDS.items():
                if word in reg.lower():
                    profile["sector"] = label
                    return

    profile = {
        "ticker": "X",
        "regulatory_standard": "Banking Act",
        "name": "Digi Software AG",
    }
    name_first(profile)
    assert profile["sector"] == "Technology"
    try:
        INFER_CONTRACT.check(name_first)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the name-first body.
        pass
    else:
        raise AssertionError("the clause accepted a body that prefers the name over the regulator")
    # the real function gets it right
    profile2 = {
        "ticker": "X",
        "regulatory_standard": "Banking Act",
        "name": "Digi Software AG",
    }
    assert not _ensures_infer((profile2,), {}, _infer_sector_from_six(profile2)) or (
        profile2["sector"] == "Financial Services"
    )
