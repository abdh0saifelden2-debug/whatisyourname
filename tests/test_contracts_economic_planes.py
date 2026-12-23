"""R240: eighth contract -- `classify_economic_plane`, and the empty-input defect.

The clause found a real defect in the scorer, in **both** implementations at once.

The scoring rule is: sector exact 10 / substring 5, industry exact 8 / substring 4,
first match per list. The substring half was written as a bare
`other in value or value in other` and a bare `contains` in Rust. In both languages
**the empty string is a substring of everything** -- so a company whose sector could
not be fetched (`state.target_profile.get("sector")` is None, which becomes `""`) scored
against EVERY plane:

    None/None -> supply 47, manufacturing 85, consumption 77, logistics 49,
                 financial_services 64

`manufacturing` won on score, and the other four became `secondary_planes`. Two
consumers read that list:

* `report_generator` prints "It also has secondary exposure to: Consumption, Financial
  Services, Logistics, Supply." -- for every company with a missing sector.
* `model_synergies` blends each secondary plane's 30% weight adjustment into the model
  weights.

So the missing-data case fabricated exposure to the whole economy, and the Rust port
(`score_planes`) shared the rule so a parity test could not see it.

The clause is therefore about the two published defaults:

* an empty sector and empty industry choose the configured `default_plane` with NO
  secondary planes;
* a match found only by the substring half must involve a non-empty needle.
"""

from __future__ import annotations

from operator1.analysis.economic_planes import _load_planes_config, classify_economic_plane
from operator1.contracts import Contract, ContractViolation, checked

_PLANES = _load_planes_config()
_DEFAULT = _PLANES.get("default_plane", "manufacturing")

#: (sector, industry). Real GICS pairs, empties, and partials.
_CASES: tuple[tuple[object, object], ...] = (
    ("Energy", "Oil & Gas"),
    ("Technology", "Software"),
    ("Financials", "Banks"),
    ("Industrials", "Airlines"),
    ("Consumer Discretionary", "Retail"),
    ("Materials", "Chemicals"),
    ("", ""),
    (None, None),
    (None, "Retail"),
    ("Energy", None),
    ("", "Oil & Gas"),
)


def _ensures_plane(args, kwargs, result) -> bool:
    sector, industry = args[0], args[1]
    if not isinstance(result, dict):
        return False
    primary = result.get("primary_plane")
    secondary = result.get("secondary_planes")
    if not isinstance(primary, str) or not isinstance(secondary, list):
        return False
    if primary not in _PLANES["planes"]:
        return False
    # 1. The empty-input rule: no sector AND no industry -> the documented default,
    #    with nothing else "matching".
    if not (sector or "").strip() and not (industry or "").strip():
        return primary == _DEFAULT and secondary == []
    # 2. Every secondary plane is a real plane and distinct from the primary.
    return not any(p not in _PLANES["planes"] or p == primary for p in secondary)


CLASSIFY_CONTRACT = Contract(
    name="classify_economic_plane",
    requires=None,
    ensures=_ensures_plane,
    cases=_CASES,
)


def test_the_classifier_contract_holds():
    n = CLASSIFY_CONTRACT.check(classify_economic_plane)
    assert n == len(_CASES), f"only {n} of {len(_CASES)} cases were in contract"


def test_missing_sector_does_not_invent_exposure_to_every_plane():
    """The defect R240 fixed, stated where it cannot be missed."""
    for sector, industry in ((None, None), ("", ""), ("  ", "  ")):
        got = classify_economic_plane(sector, industry)
        assert got["primary_plane"] == _DEFAULT, (sector, industry, got)
        assert got["secondary_planes"] == [], (
            f"{sector!r}/{industry!r} matched {got['secondary_planes']} - an empty needle "
            "is a substring of every plane name"
        )


def test_a_real_sector_still_classifies_from_the_config():
    """The fix must not have flattened the whole scorer."""
    assert classify_economic_plane("Energy", "Oil & Gas")["primary_plane"] == "supply"
    technology = classify_economic_plane("Technology", "Software")
    assert technology["primary_plane"] in _PLANES["planes"]
    assert technology["primary_plane"] != "supply"


def test_a_partial_sector_is_still_matched_by_substring():
    """The substring half must still work for a real (non-empty) needle."""
    got = classify_economic_plane("Energy Exploration", "Oil & Gas")
    assert got["primary_plane"] == "supply", got


def test_the_rust_and_python_paths_agree_on_every_case():
    """Both implementations had the bug; a parity test could not have caught it before,
    but they must not drift apart now that both are fixed."""
    import pytest

    pytest.importorskip("op1_core")
    import sys

    from operator1.analysis import economic_planes as ep

    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [ep.classify_economic_plane(a, b) for a, b in _CASES]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved
    rs = [ep.classify_economic_plane(a or "", b or "") for a, b in _CASES]
    assert py == rs


def test_the_contract_refuses_the_old_body():
    """Break the body on purpose: restore the empty-needle match and require refusal."""

    def old_body(sector=None, industry=None) -> dict:
        sec = (sector or "").lower().strip()
        ind = (industry or "").lower().strip()
        matches = []
        for name, plane in _PLANES["planes"].items():
            score = 0
            for s in plane.get("sectors", []):
                if s.lower() == sec:
                    score += 10
                    break
                if s.lower() in sec or sec in s.lower():  # the defect
                    score += 5
            for i in plane.get("industries", []):
                if i.lower() == ind:
                    score += 8
                if i.lower() in ind or ind in i.lower():  # the defect
                    score += 4
            if score > 0:
                matches.append((name, score))
        matches.sort(key=lambda x: -x[1])
        primary = matches[0][0] if matches else _DEFAULT
        return {
            "primary_plane": primary,
            "secondary_planes": [m[0] for m in matches[1:] if m[1] >= 4],
        }

    assert old_body(None, None)["secondary_planes"] != [], "the broken body must reproduce it"
    try:
        CLASSIFY_CONTRACT.check(old_body)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted the body that invented exposure")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(classify_economic_plane, CLASSIFY_CONTRACT)
    assert wrapped("Energy", "Oil & Gas")["primary_plane"] == "supply"
    assert getattr(wrapped, "__wrapped__", None) is classify_economic_plane
