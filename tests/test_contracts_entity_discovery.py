"""R368: hundred-and-thirty-third contract -- `entity_discovery._score_match`, the
candidate-scoring rule with its documented 40/30/15/15 weights.

The docstring states the weights verbatim:

    Scoring weights (out of 100):
      - Ticker exact match:   40 pts
      - Name similarity:      30 pts (SequenceMatcher ratio * 30)
      - Country match:        15 pts
      - Sector match:         15 pts

Measured and pinned:

* an **exact ticker match** contributes 40 (`"aapl"` against ticker `"AAPL"` counts --
  both sides are upper-cased);
* the **name similarity** is `int(SequenceMatcher(None, query.lower(), name.lower()).ratio()
  * 30)`, so `"Apple Inc"` against name `"Apple Inc"` adds exactly **30**;
* a **country match** adds 15 and a **sector match** adds 15, and both comparisons are
  case-insensitive (`"TECH"` vs sector `"tech"` matches);
* an **empty candidate dict scores 0**, and a candidate whose fields are all `None` also
  scores 0 (the `(x or "")` guards);
* therefore a candidate matching everything scores **100** only when the name similarity
  is also 1.0; measured: query `"AAPL"` against `{ticker AAPL, name "Apple Inc", country
  US, sector Technology}` scores **83** = 40 + 13 (name ratio 0.43) + 15 + 15.

**The discriminating case is the ticker weight.** A body scoring the ticker at 30 instead
of 40 still returns an int in 0-100 and would **reorder the candidate list** for any query
that is a ticker -- an exact ticker hit would no longer outrank a name match. The clause
pins the 40.

NOT pinned here: `_resolve_entity`'s network search, the LLM routing and
`discover_linked_entities`' orchestration.
"""

from __future__ import annotations

from difflib import SequenceMatcher

from operator1.contracts import Contract, ContractViolation
from operator1.steps.entity_discovery import _score_match


def _ensures_score(args, _kwargs, result) -> bool:
    query, candidate, target_country, target_sector = args
    if not isinstance(result, int):
        return False
    # THE RULE: the four documented weighted components
    expected = 0
    cand_ticker = (candidate.get("ticker") or "").upper()
    if cand_ticker and cand_ticker == query.upper():
        expected += 40
    cand_name = (candidate.get("name") or "").lower()
    ratio = SequenceMatcher(None, query.lower(), cand_name).ratio()
    expected += int(ratio * 30)
    cand_country = (candidate.get("country") or "").upper()
    if cand_country and cand_country == target_country.upper():
        expected += 15
    cand_sector = (candidate.get("sector") or "").lower()
    if cand_sector and cand_sector == target_sector.lower():
        expected += 15
    return result == expected


_FULL = {"ticker": "AAPL", "name": "Apple Inc", "country": "US", "sector": "Technology"}
_CASES = (
    ("AAPL", _FULL, "US", "Technology"),
    ("Apple Inc", _FULL, "GB", "Energy"),
    ("aapl", _FULL, "", ""),
    ("AAPL", {}, "US", "Technology"),
    ("x", {"sector": "tech"}, "US", "TECH"),
    (
        "x",
        {"ticker": None, "name": None, "country": None, "sector": None},
        "US",
        "Tech",
    ),
    ("Apple", _FULL, "US", "technology"),
)

SCORE_CONTRACT = Contract(name="_score_match", requires=None, ensures=_ensures_score, cases=_CASES)


def test_the_score_contract_holds():
    assert SCORE_CONTRACT.check(_score_match) == len(_CASES)


def test_an_exact_ticker_match_contributes_forty():
    got = _score_match("aapl", _FULL, "", "")
    # 40 ticker + name ratio ("aapl" vs "apple inc") * 30, case-insensitively
    ratio = SequenceMatcher(None, "aapl", "apple inc").ratio()
    assert got == 40 + int(ratio * 30), got


def test_an_exact_name_contributes_thirty():
    got = _score_match("Apple Inc", _FULL, "GB", "Energy")
    assert got == 30, got


def test_country_and_sector_each_add_fifteen_case_insensitively():
    got = _score_match("x", {"sector": "tech"}, "US", "TECH")
    assert got == 15, got
    assert _score_match("x", {"country": "us"}, "US", "") == 15


def test_an_empty_or_none_valued_candidate_scores_zero():
    assert _score_match("AAPL", {}, "US", "Technology") == 0
    none_fields = {"ticker": None, "name": None, "country": None, "sector": None}
    assert _score_match("x", none_fields, "US", "Tech") == 0


def test_a_fully_matching_candidate_scores_eighty_three_for_the_aapl_fixture():
    got = _score_match("AAPL", _FULL, "US", "Technology")
    assert got == 83, got


def test_the_contract_refuses_a_body_that_scores_the_ticker_at_thirty():
    def ticker_30(query: str, candidate: dict, target_country: str, target_sector: str) -> int:
        """The pre-contract shortcut: the ticker weight is 30 instead of 40."""
        score = 0
        cand_ticker = (candidate.get("ticker") or "").upper()
        if cand_ticker and cand_ticker == query.upper():
            score += 30
        cand_name = (candidate.get("name") or "").lower()
        score += int(SequenceMatcher(None, query.lower(), cand_name).ratio() * 30)
        cand_country = (candidate.get("country") or "").upper()
        if cand_country and cand_country == target_country.upper():
            score += 15
        cand_sector = (candidate.get("sector") or "").lower()
        if cand_sector and cand_sector == target_sector.lower():
            score += 15
        return score

    args = ("aapl", _FULL, "", "")
    assert ticker_30(*args) == 43
    try:
        SCORE_CONTRACT.check(ticker_30)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the 30-point ticker weight.
        pass
    else:
        raise AssertionError("the clause accepted a 30-point ticker weight")
    assert not _ensures_score(args, {}, ticker_30(*args)), (
        "the clause accepted the shifted ticker weight"
    )
