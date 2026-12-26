"""R386: hundred-and-fifty-first contract -- `fuzzy_pdf_parser._apply_accounting_identities`,
the double-entry identity with its 10% tolerance and its two derivation paths.

The docstring states the identity and the cases:

    "Apply double-entry bookkeeping identities to validate and derive values.
    Identity: Total Assets = Total Liabilities + Total Equity
    Cases:
    1. All three present but don't balance -> trust equity + liabilities, recompute assets
       (equity is usually the most reliable from PDFs).
    2. Assets and equity present but no liabilities -> derive liabilities.
    4. Only equity or only assets present -> keep as-is (can't validate)."

The body states the tolerance at its site: "Check if extracted total_assets is reasonably
close to identity" -- `abs(ta - derived_ta) / derived_ta > 0.1` replaces the value.

Measured and pinned:

* **a balanced set is untouched** (300 = 100 + 200);
* **within 10% is kept** (305 vs 300: 1.7% off, unchanged);
* **more than 10% off is replaced by the derived value** (360 vs 300 -> **300**);
* **assets missing but equity and liabilities present -> `total_assets` is DERIVED and
  appended** (100 + 200 -> 300);
* **liabilities missing but assets and equity present -> `total_liabilities` is derived**
  (300 - 200 -> 100);
* **a negative derivation is NOT appended**: `total_assets` 100 with equity 200 would give
  -100, and the set is returned unchanged (the `if derived_tl >= 0` guard);
* **only equity or only assets present -> returned as-is**;
* `[]` in, `[]` out.

**The discriminating case is the 10% tolerance.** A body that recomputed `total_assets`
whenever the identity was violated at ANY size still returns a three-key dict and would
**overwrite a correctly-extracted 305 with 300** -- a value the PDF actually reported,
replaced by a derived one on a rounding difference. The clause pins the 5%-off case.

NOT pinned here: `_extract_from_table`, `_extract_from_text`, the OCR cache and the segment
parsers.
"""

from __future__ import annotations

from operator1.clients.fuzzy_pdf_parser import _apply_accounting_identities
from operator1.contracts import Contract, ContractViolation


def _rows(**kwargs: float) -> list[dict]:
    return [{"concept": key, "value": value} for key, value in kwargs.items()]


def _show(rows: list[dict]) -> dict[str, float]:
    return {r["concept"]: r["value"] for r in rows}


def _ensures_identity(args, _kwargs, result) -> bool:
    rows = args[0]
    if not isinstance(result, list):
        return False
    if not rows:
        return result == []
    values = {r["concept"]: r["value"] for r in rows}
    ta = values.get("total_assets")
    tl = values.get("total_liabilities")
    te = values.get("total_equity")
    # THE RULE: with equity and liabilities, derive or validate assets at a 10% tolerance
    if te is not None and tl is not None:
        derived_ta = te + tl
        if ta is not None:
            if derived_ta > 0 and abs(ta - derived_ta) / derived_ta > 0.1:
                expected = dict(values)
                expected["total_assets"] = derived_ta
                return _show(result) == expected
            return _show(result) == values
        # ta missing -> the derived row is appended
        expected = dict(values)
        expected["total_assets"] = derived_ta
        return _show(result) == expected
    # THE RULE: assets + equity, no liabilities -> derive liabilities only when non-negative
    if te is not None and ta is not None and tl is None:
        derived_tl = ta - te
        if derived_tl >= 0:
            expected = dict(values)
            expected["total_liabilities"] = derived_tl
            return _show(result) == expected
        return _show(result) == values
    # THE RULE: anything else is returned as-is
    return _show(result) == values


# The function MUTATES its input in place (`ta_row["value"] = derived_ta` and appended
# rows), so `Contract.check` over shared fixtures would hand the clause the ALREADY-MUTATED
# input: with the tolerance forced to 0.0 the shared-fixture check still passed (measured).
# The wrapper below copies its input, so the clause always sees the PRE-call rows.
_CASES = (
    ([],),
    (_rows(total_assets=300, total_liabilities=100, total_equity=200),),
    (_rows(total_assets=305, total_liabilities=100, total_equity=200),),
    (_rows(total_assets=360, total_liabilities=100, total_equity=200),),
    (_rows(total_liabilities=100, total_equity=200),),
    (_rows(total_assets=300, total_equity=200),),
    (_rows(total_assets=100, total_equity=200),),
    (_rows(total_equity=200),),
    (_rows(total_assets=300),),
)


def _identity_copied(rows: list[dict]) -> list[dict]:
    """`_apply_accounting_identities` on a COPY, so the clause sees the pre-call input."""
    return _apply_accounting_identities([dict(r) for r in rows])


IDENTITY_CONTRACT = Contract(
    name="_apply_accounting_identities",
    requires=None,
    ensures=_ensures_identity,
    cases=_CASES,
)


def test_the_identity_contract_holds():
    assert IDENTITY_CONTRACT.check(_identity_copied) == len(_CASES)


def test_a_balanced_set_is_untouched():
    got = _show(
        _apply_accounting_identities(
            _rows(total_assets=300, total_liabilities=100, total_equity=200)
        )
    )
    assert got == {"total_assets": 300, "total_liabilities": 100, "total_equity": 200}


def test_within_ten_percent_is_kept_and_beyond_is_replaced():
    """The discriminating rule: a 5%-off value the PDF reported must survive."""
    kept = _show(
        _apply_accounting_identities(
            _rows(total_assets=305, total_liabilities=100, total_equity=200)
        )
    )
    assert kept["total_assets"] == 305, "a within-tolerance value was replaced"
    fixed = _show(
        _apply_accounting_identities(
            _rows(total_assets=360, total_liabilities=100, total_equity=200)
        )
    )
    assert fixed["total_assets"] == 300, "a >10%-off value was not recomputed"


def test_missing_assets_are_derived_and_appended():
    got = _show(_apply_accounting_identities(_rows(total_liabilities=100, total_equity=200)))
    assert got == {"total_liabilities": 100, "total_equity": 200, "total_assets": 300}


def test_missing_liabilities_are_derived_when_non_negative():
    got = _show(_apply_accounting_identities(_rows(total_assets=300, total_equity=200)))
    assert got == {"total_assets": 300, "total_equity": 200, "total_liabilities": 100}


def test_a_negative_liability_derivation_is_not_appended():
    got = _show(_apply_accounting_identities(_rows(total_assets=100, total_equity=200)))
    assert got == {"total_assets": 100, "total_equity": 200}, got
    assert "total_liabilities" not in got


def test_partial_and_empty_inputs_are_returned_as_is():
    assert _show(_apply_accounting_identities(_rows(total_equity=200))) == {"total_equity": 200}
    assert _show(_apply_accounting_identities(_rows(total_assets=300))) == {"total_assets": 300}
    assert _apply_accounting_identities([]) == []


def test_the_contract_refuses_a_body_that_ignores_the_tolerance():
    def always_recompute(rows: list[dict]) -> list[dict]:
        """The pre-contract shortcut: any imbalance replaces total_assets."""
        out = [dict(r) for r in rows]
        values = {r["concept"]: r for r in out}
        ta_row, tl_row, te_row = (
            values.get("total_assets"),
            values.get("total_liabilities"),
            values.get("total_equity"),
        )
        if te_row and tl_row and ta_row:
            derived = te_row["value"] + tl_row["value"]
            if ta_row["value"] != derived:
                ta_row["value"] = derived
        return out

    frame = _rows(total_assets=305, total_liabilities=100, total_equity=200)
    broken = always_recompute(frame)
    assert _show(broken)["total_assets"] == 300
    try:
        IDENTITY_CONTRACT.check(always_recompute)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the tolerance-blind body.
        pass
    else:
        raise AssertionError("the clause accepted a body with no 10% tolerance")
    assert not _ensures_identity((frame,), {}, broken), (
        "the clause accepted a replaced within-tolerance value"
    )
