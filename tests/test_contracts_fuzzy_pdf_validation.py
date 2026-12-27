"""R385: hundred-and-fiftieth contract -- `fuzzy_pdf_parser._validate_extracted_rows`, the
four documented sanity checks and the exact-equality trap they exist for.

The docstring states the rules verbatim:

    "Remove extracted values that fail basic sanity checks.
    Rules:
    - Goodwill and intangible_assets must be non-negative
    - total_assets must not equal total_liabilities exactly (segment confusion)
    - gross_profit must be at least 1% of revenue if both present
    - If total_assets < total_equity, drop total_assets (likely segment value)"

Measured and pinned (each rule on its own fixture):

* **a negative goodwill or intangible_assets is dropped** (`-5` / `-1` removed, revenue
  kept);
* **`total_assets == total_liabilities` exactly drops `total_liabilities`** (the "Total
  Equity and Liabilities" row confusion); and when that equality holds **and**
  `ta > 5 * total_equity` **both** are dropped (measured `600 == 600` with equity 100
  leaves only the equity);
* **`total_assets < total_equity` drops `total_assets`** (a segment value);
* **`gross_profit` must be between 1% and 100% of revenue**: `gp/rev < 0.01` (5 / 1000) is
  dropped, **`gp > rev` is dropped**, and a healthy 400 / 1000 survives;
* **`[]` in, `[]` out**; and a healthy row set is returned unchanged.

**The discriminating case is the exact-equality rule.** A body that skipped the
`ta == tl` check still returns a validated list and would keep a **`total_liabilities`
equal to `total_assets`** -- the "Total Equity and Liabilities" text row read as a value,
which is precisely the segment confusion the rule names. The clause pins it.

NOT pinned here: `_apply_accounting_identities` (called at the end, its own contract
would be another row) and the PDF extractors.
"""

from __future__ import annotations

from operator1.clients.fuzzy_pdf_parser import _validate_extracted_rows
from operator1.contracts import Contract, ContractViolation


def _rows(**kwargs: float) -> list[dict]:
    return [{"concept": key, "value": value} for key, value in kwargs.items()]


def _values(rows: list[dict]) -> dict[str, float]:
    return {r["concept"]: r["value"] for r in rows}


def _ensures_validation(args, _kwargs, result) -> bool:
    rows = args[0]
    if not isinstance(result, list):
        return False
    if not rows:
        return result == []
    values = {r["concept"]: r["value"] for r in rows}
    to_remove: set[str] = set()
    # THE RULE: goodwill and intangibles cannot be negative
    if values.get("goodwill", 0) < 0:
        to_remove.add("goodwill")
    if values.get("intangible_assets", 0) < 0:
        to_remove.add("intangible_assets")
    # THE RULE: an exact ta == tl is the Total-Equity-and-Liabilities row confusion
    ta = values.get("total_assets")
    tl = values.get("total_liabilities")
    if ta is not None and tl is not None and ta == tl:
        to_remove.add("total_liabilities")
        te = values.get("total_equity")
        if te is not None and ta > te * 5:
            to_remove.add("total_assets")
    # THE RULE: ta < te is a segment value, not a total
    if (ta is not None and values.get("total_equity") is not None) and (
        ta < values["total_equity"]
    ):
        to_remove.add("total_assets")
    # THE RULE: gross_profit between 1% and 100% of revenue
    rev = values.get("revenue")
    gp = values.get("gross_profit")
    if rev is not None and gp is not None and rev > 0 and (gp / rev < 0.01 or gp > rev):
        to_remove.add("gross_profit")
    kept = {r["concept"] for r in rows} - to_remove
    # `_apply_accounting_identities` may add derived rows; every ORIGINAL kept concept must
    # still be present and every removed one absent.
    got = {r["concept"] for r in result}
    return kept <= got and not (to_remove & got)


_CASES = (
    ([],),
    (_rows(goodwill=-5, revenue=100),),
    (_rows(intangible_assets=-1, revenue=100),),
    (_rows(total_assets=100, total_liabilities=100),),
    (_rows(total_assets=600, total_liabilities=600, total_equity=100),),
    (_rows(total_assets=50, total_equity=100),),
    (_rows(revenue=1000, gross_profit=5),),
    (_rows(revenue=100, gross_profit=150),),
    (_rows(revenue=1000, gross_profit=400),),
)

VALIDATION_CONTRACT = Contract(
    name="_validate_extracted_rows",
    requires=None,
    ensures=_ensures_validation,
    cases=_CASES,
)


def test_the_validation_contract_holds():
    assert VALIDATION_CONTRACT.check(_validate_extracted_rows) == len(_CASES)


def test_negative_goodwill_and_intangibles_are_dropped():
    assert _values(_validate_extracted_rows(_rows(goodwill=-5, revenue=100))) == {"revenue": 100}
    assert _values(_validate_extracted_rows(_rows(intangible_assets=-1, revenue=100))) == {
        "revenue": 100
    }


def test_an_exact_assets_equals_liabilities_drops_the_liabilities():
    """The discriminating rule: the Total-Equity-and-Liabilities row confusion."""
    got = _values(_validate_extracted_rows(_rows(total_assets=100, total_liabilities=100)))
    assert got == {"total_assets": 100}, got
    both = _values(
        _validate_extracted_rows(_rows(total_assets=600, total_liabilities=600, total_equity=100))
    )
    assert both == {"total_equity": 100}, both


def test_assets_below_equity_drops_the_assets():
    assert _values(_validate_extracted_rows(_rows(total_assets=50, total_equity=100))) == {
        "total_equity": 100
    }


def test_gross_profit_must_be_between_one_percent_and_revenue():
    assert _values(_validate_extracted_rows(_rows(revenue=1000, gross_profit=5))) == {
        "revenue": 1000
    }
    assert _values(_validate_extracted_rows(_rows(revenue=100, gross_profit=150))) == {
        "revenue": 100
    }
    assert _values(_validate_extracted_rows(_rows(revenue=1000, gross_profit=400))) == {
        "revenue": 1000,
        "gross_profit": 400,
    }


def test_an_empty_list_is_returned_as_is():
    assert _validate_extracted_rows([]) == []


def test_the_contract_refuses_a_body_without_the_exact_equality_check():
    def no_equality_check(rows: list[dict]) -> list[dict]:
        """The pre-contract shortcut: the `ta == tl` rule removed."""
        from operator1.clients.fuzzy_pdf_parser import _apply_accounting_identities

        values = {r["concept"]: r["value"] for r in rows}
        to_remove: set[str] = set()
        if values.get("goodwill", 0) < 0:
            to_remove.add("goodwill")
        if values.get("intangible_assets", 0) < 0:
            to_remove.add("intangible_assets")
        rev, gp = values.get("revenue"), values.get("gross_profit")
        if rev is not None and gp is not None and rev > 0 and (gp / rev < 0.01 or gp > rev):
            to_remove.add("gross_profit")
        kept = [r for r in rows if r["concept"] not in to_remove]
        return _apply_accounting_identities(kept)

    frame = _rows(total_assets=100, total_liabilities=100)
    broken = _values(no_equality_check(frame))
    assert "total_liabilities" in broken
    try:
        VALIDATION_CONTRACT.check(no_equality_check)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the equality-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body that keeps ta == tl")
    assert not _ensures_validation((frame,), {}, no_equality_check(frame)), (
        "the clause accepted an equal total_liabilities"
    )
