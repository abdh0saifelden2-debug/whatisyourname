"""R534: three-hundred-and-twenty-fifth contract -- the Step 3 fact-diff harness.

`plans/arelle-us-xbrl-migration-plan.md` Step 3 is the gate before any deletion: extract
the same filing's facts twice (current path vs Arelle), diff, and **classify every
mismatch** into `custom_parser_bug` or `real_edge_case`. `operator1/clients/arelle_diff.py`
is that harness, kept pure (no Arelle import) so it is testable without the dependency.

The rule these tests pin is the honesty rule: **a report is not clean while any row is
unclassified.** A diff that reports "all clean" while carrying unjudged rows is exactly
the kind of silent pass this engagement keeps finding.
"""

from __future__ import annotations

import importlib.util
import pathlib
import zipfile

from operator1.clients.arelle_diff import (
    CUSTOM_PARSER_BUG,
    REAL_EDGE_CASE,
    TRANSFORM_UNAVAILABLE,
    UNCLASSIFIED,
    diff_fact_sets,
    fact_key,
)


def _fact(
    qname="us-gaap:Assets", value="100", unit="usd", end="2026-06-27", dims=None, start="", fmt=""
):
    """One fact dict. `fmt` is the iXBRL transform name (R547: the diff names the cause)."""
    return {
        "qname": qname,
        "value": value,
        "unit": unit,
        "context_end_date": end,
        "context_start_date": start,
        "dimensions": dims or {},
        "format": fmt,
    }


# ---------------------------------------------------------------------------
# 1. The identity of a fact
# ---------------------------------------------------------------------------


def test_fact_key_is_concept_period_unit_dimensions() -> None:
    """The period is (end, unit, START) -- the start date is required, not optional.

    Measured: the fixture's 858 facts give only 634 distinct keys on (concept, end date,
    unit, dimensions); the 10-Q reports the three-month AND nine-month periods ending on
    the SAME date. With the start date the count is 776.
    """
    k = fact_key(_fact())
    assert k == ("us-gaap:Assets", "2026-06-27", "usd", "", ())


def test_dimension_order_does_not_change_the_key() -> None:
    a = _fact(dims={"srt:Axis": "aapl:A", "srt:Other": "aapl:B"})
    b = _fact(dims={"srt:Other": "aapl:B", "srt:Axis": "aapl:A"})
    assert fact_key(a) == fact_key(b)


def test_a_different_date_is_a_different_fact() -> None:
    assert fact_key(_fact(end="2026-06-27")) != fact_key(_fact(end="2026-03-28"))


# ---------------------------------------------------------------------------
# 2. Matched facts
# ---------------------------------------------------------------------------


def test_identical_sets_are_clean() -> None:
    r = diff_fact_sets([_fact()], [_fact()])
    assert r.matched == 1
    assert r.mismatches == []
    assert r.is_clean


def test_float_noise_is_not_a_mismatch() -> None:
    """A 1e-12 relative difference is float noise on a reported figure."""
    r = diff_fact_sets([_fact(value="100.0000000001")], [_fact(value="100")])
    assert r.matched == 1
    assert r.is_clean


def test_a_real_value_difference_is_a_mismatch() -> None:
    """A 1000x scale error must not be swallowed by the tolerance."""
    r = diff_fact_sets([_fact(value="100000")], [_fact(value="100")])
    assert r.matched == 0
    assert len(r.mismatches) == 1
    assert r.mismatches[0].kind == "value_differs"


def test_two_periods_ending_the_same_day_do_not_collide() -> None:
    """The 10-Q reports 3-month and 9-month periods BOTH ending 2026-06-27."""
    q = _fact(value="109417", start="2026-03-29")
    y = _fact(value="364357", start="2025-09-28")
    r = diff_fact_sets([q, y], [q, y])
    assert r.matched == 2, "both periods must be separate facts"
    assert r.is_clean


def test_a_duplicate_key_with_different_values_is_reported() -> None:
    """Measured: 1 key in the fixture carries 4 different values; last-one-wins hid it."""
    r = diff_fact_sets([_fact(value="64"), _fact(value="23")], [])
    kinds = [m.kind for m in r.mismatches]
    assert "duplicate_key_custom" in kinds


def test_a_duplicate_key_with_the_same_value_is_not_a_conflict() -> None:
    """Measured: 66 keys repeat with the SAME value -- a harmless repeat, not a conflict."""
    dup = [_fact(value="100"), _fact(value="100")]
    r = diff_fact_sets(dup, dup)
    assert [m.kind for m in r.mismatches] == []
    assert r.matched == 1


# ---------------------------------------------------------------------------
# 3. The two buckets the plan names, and the third that keeps it honest
# ---------------------------------------------------------------------------


def test_a_fact_only_arelle_has_is_a_custom_parser_bug() -> None:
    """The documented 'Unmapped edgartools concept' drop is this bucket."""
    r = diff_fact_sets([], [_fact(qname="us-gaap:Revenues")])
    assert len(r.mismatches) == 1
    m = r.mismatches[0]
    assert m.kind == "only_arelle"
    assert m.bucket == CUSTOM_PARSER_BUG
    assert m.classified_by == "rule"


def test_a_dimensioned_fact_only_custom_has_is_a_real_edge_case() -> None:
    """Arelle excludes dimensional facts by design; that one must be preserved."""
    r = diff_fact_sets([_fact(dims={"srt:Axis": "aapl:A"})], [])
    assert len(r.mismatches) == 1
    m = r.mismatches[0]
    assert m.kind == "only_custom"
    assert m.bucket == REAL_EDGE_CASE


def test_an_ixt_sec_fact_only_custom_is_transform_unavailable() -> None:
    """R547 -- the MEASURED cause of all 17 only_custom rows in this filing.

    An `ixt-sec:*` transform cannot be resolved by Arelle (the SEC plugin is not in the
    arelle-release wheel), so it marks the fact INVALID and `facts()` skips it. Measured:
    858 - 841 = 17, exactly the 17 ixt-sec facts in the fixture.
    """
    r = diff_fact_sets([_fact(fmt="ixt-sec:entityfilercategoryen")], [])
    assert len(r.mismatches) == 1
    m = r.mismatches[0]
    assert m.kind == "only_custom"
    assert m.bucket == TRANSFORM_UNAVAILABLE
    assert m.classified_by == "rule"
    assert "ixt-sec" in m.note


def test_the_ixt_sec_rule_beats_the_dimension_rule() -> None:
    """14 of the 17 were bucketed real_edge_case with a WRONG reason ("dimensions the
    Arelle path excluded"). The transform cause must win: a dimensioned ixt-sec fact is
    still transform_unavailable."""
    r = diff_fact_sets([_fact(fmt="ixt-sec:stateprovnameen", dims={"srt:Axis": "aapl:A"})], [])
    m = r.mismatches[0]
    assert m.bucket == TRANSFORM_UNAVAILABLE, "the transform cause must outrank dimensions"


def test_an_undimensioned_fact_only_custom_has_is_unclassified() -> None:
    """No rule can say which side is wrong -- so it stays unclassified, not guessed."""
    r = diff_fact_sets([_fact()], [])
    assert len(r.mismatches) == 1
    m = r.mismatches[0]
    assert m.kind == "only_custom"
    assert m.bucket == UNCLASSIFIED
    assert m.classified_by == "none"


# ---------------------------------------------------------------------------
# 4. The honesty rule: unclassified means NOT clean
# ---------------------------------------------------------------------------


def test_an_unclassified_row_makes_the_report_not_clean() -> None:
    r = diff_fact_sets([_fact()], [])
    assert r.unclassified, "this row has no rule-based bucket"
    assert not r.is_clean, "a report with unjudged rows must never read as clean"


def test_a_fully_classified_report_is_clean() -> None:
    r = diff_fact_sets([_fact(dims={"srt:Axis": "aapl:A"})], [_fact(qname="us-gaap:Revenues")])
    assert r.unclassified == []
    assert r.is_clean


def test_counts_name_every_bucket() -> None:
    r = diff_fact_sets(
        [_fact(), _fact(dims={"srt:Axis": "aapl:A"})], [_fact(qname="us-gaap:Revenues")]
    )
    c = r.counts()
    assert c["matched"] == 0
    assert c["mismatches"] == 3
    assert c[UNCLASSIFIED] == 1
    assert c[REAL_EDGE_CASE] == 1
    assert c[CUSTOM_PARSER_BUG] == 1


# ---------------------------------------------------------------------------
# 4b. The Step 3 driver's custom-path reader (pure, no Arelle)
# ---------------------------------------------------------------------------

_SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "arelle_step3_diff.py"
_FIXTURE = (
    pathlib.Path(__file__).resolve().parent / "fixtures" / "arelle" / "aapl-20260627-xbrl.zip"
)


def _load_script():
    spec = importlib.util.spec_from_file_location("arelle_step3_diff", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_custom_reader_reads_the_real_fixture() -> None:
    """Measured against the committed filing: >1000 Inline XBRL facts, each with a value."""
    mod = _load_script()
    with zipfile.ZipFile(_FIXTURE) as z:
        with z.open("aapl-20260627.htm") as fh:
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=".htm", delete=False) as tmp:
                tmp.write(fh.read())
                path = pathlib.Path(tmp.name)
    try:
        facts_out = mod._custom_path_facts(path)
    finally:
        path.unlink(missing_ok=True)
    # 860 Inline XBRL fact ELEMENTS (762 nonFraction + 98 nonNumeric) of which exactly 2
    # carry no text -- the reader keeps the 858 that have a value.
    assert len(facts_out) == 858
    assert all(f["qname"] and f["value"] for f in facts_out)


def test_the_custom_reader_applies_scale_and_sign() -> None:
    """A raw text read is not comparable with Arelle: measured, 661 facts carry scale=6,
    31 scale=3, 18 scale=-2, 16 scale=9 and 54 carry sign="-". Without the transformation
    the diff would report a value mismatch on nearly every fact.
    """
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    cases = [
        # (scale, sign, text, expected)
        ("6", None, "109,417", "109417000000"),
        ("0", None, "54", "54"),
        ("-2", None, "1234", "12.34"),
        ("3", "-", "500", "-500000"),
        (None, None, "42", "42"),
    ]
    for scale, sign, text, expected in cases:
        attrs = 'name="us-gaap:X" contextRef="c"'
        if scale is not None:
            attrs += f' scale="{scale}"'
        if sign is not None:
            attrs += f' sign="{sign}"'
        elem = ET.fromstring(f"<ix:nonFraction xmlns:ix='{ns}' {attrs}>{text}</ix:nonFraction>")
        assert mod._ix_value(elem, text) == expected, (scale, sign, text)


def test_a_continued_fact_reads_its_whole_text() -> None:
    """R544: 13 facts in the fixture carry `continuedAt` (16 continuation elements).

    Reading only the fact element takes the first fragment; the rest of a TextBlock is
    silently lost while the KEY still matches -- the value_differs shape the report showed.
    """
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    doc = ET.fromstring(
        f"<html xmlns:ix='{ns}'>"
        f"<ix:nonNumeric name='us-gaap:X' contextRef='c' continuedAt='c1'>first </ix:nonNumeric>"
        f"<ix:continuation id='c1' continuedAt='c2'>second </ix:continuation>"
        f"<ix:continuation id='c2'>third</ix:continuation>"
        f"</html>"
    )
    by_id = {e.get("id"): e for e in doc.iter() if e.get("id")}
    fact = next(e for e in doc.iter() if e.tag.endswith("nonNumeric"))
    assert mod._continuation_text(fact, by_id).strip() == "first second third"


def test_a_broken_continuation_chain_terminates() -> None:
    """A `continuedAt` pointing at a missing id must not loop or crash."""
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    doc = ET.fromstring(
        f"<html xmlns:ix='{ns}'>"
        f"<ix:nonNumeric name='us-gaap:X' contextRef='c' continuedAt='missing'>only</ix:nonNumeric>"
        f"</html>"
    )
    fact = next(e for e in doc.iter() if e.tag.endswith("nonNumeric"))
    assert mod._continuation_text(fact, {}).strip() == "only"


def test_escaped_markup_does_not_make_the_same_text_a_mismatch() -> None:
    """R544: Arelle returns escaped INNER XML for escape="true"; a plain reader flattens it.

    Measured: 27 facts carry escape="true" and none maps to a canonical field, so this
    never touches a statement figure.
    """
    from operator1.clients.arelle_diff import diff_fact_sets

    marked = _fact(value="<div><span>Revenue</span> grew 5%</div>")
    flat = _fact(value="Revenue grew 5%")
    r = diff_fact_sets([flat], [marked])
    assert r.matched == 1, "the same text with different markup is the same fact"
    assert r.mismatches == []


def test_a_tag_between_words_does_not_insert_a_space() -> None:
    """R546: tags are removed to EMPTY, not to a space.

    Measured on `us-gaap:BasisOfAccountingPolicyPolicyTextBlock`: a plain reader's
    `itertext()` gives `...PreparationThe condensed...` while Arelle's escaped inner XML
    gives `...Preparation The condensed...` if each tag becomes a space -- a mismatch at
    char 37 that was purely the strip's fault. 15/15 escaped facts agree with the empty
    replacement.
    """
    from operator1.clients.arelle_diff import diff_fact_sets

    flat = _fact(value="PreparationThe condensed statements")
    marked = _fact(value="&lt;div&gt;Preparation&lt;/div&gt;The condensed statements")
    r = diff_fact_sets([flat], [marked])
    assert r.matched == 1, "a tag boundary must not create a space"
    assert r.mismatches == []


def test_escaped_entities_are_unescaped_before_comparing() -> None:
    """Arelle escapes markup as ENTITIES (`&lt;div&gt;`), not literal tags.

    Measured: 23 value_differs rows survived the literal-tag strip for this reason.
    """
    from operator1.clients.arelle_diff import _strip_markup

    assert _strip_markup("&lt;div style='x'&gt;Revenue grew 5%&lt;/div&gt;") == "Revenue grew 5%"
    assert _strip_markup("<div>Revenue grew 5%</div>") == "Revenue grew 5%"


def test_a_real_text_difference_is_still_a_mismatch() -> None:
    """The complement: stripping markup must not make every text compare equal."""
    from operator1.clients.arelle_diff import diff_fact_sets

    r = diff_fact_sets([_fact(value="Revenue grew 5%")], [_fact(value="Revenue grew 7%")])
    assert [m.kind for m in r.mismatches] == ["value_differs"]


def test_the_fixed_boolean_formats_render_as_arelle_does() -> None:
    """R543: measured, dei facts carry ixt:fixed-true / fixed-false and the glyphs
    (U+2612/U+2610) read as raw text. Arelle's FunctionIxt renders "true"/"false"."""
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    for fmt, glyph, expected in (
        ("ixt:fixed-true", "\u2612", "true"),
        ("ixt:fixed-false", "\u2610", "false"),
    ):
        elem = ET.fromstring(
            f"<ix:nonNumeric xmlns:ix='{ns}' name='dei:X' contextRef='c' "
            f"format='{fmt}'>{glyph}</ix:nonNumeric>"
        )
        assert mod._ix_value(elem, glyph) == expected


def test_the_monthname_date_format_becomes_an_iso_date() -> None:
    """`June 27, 2026` -> `2026-06-27` (Arelle `datemonthdayyearen`)."""
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    text = "June\u00a027, 2026"
    elem = ET.fromstring(
        f"<ix:nonNumeric xmlns:ix='{ns}' name='dei:DocumentPeriodEndDate' contextRef='c' "
        f"format='ixt:date-monthname-day-year-en'>{text}</ix:nonNumeric>"
    )
    assert mod._ix_value(elem, text) == "2026-06-27"


def test_the_sec_plugin_transforms_are_not_implemented() -> None:
    """`ixt-sec:*` transforms need the SEC plugin, which load_filing does not pass.

    Measured: without it Arelle marks those facts INVALID and `facts()` skips them, so the
    diff sees them as `only_custom`. This reader must NOT invent their output -- it returns
    the text unchanged, which keeps the mismatch VISIBLE in the report.
    """
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    elem = ET.fromstring(
        f"<ix:nonNumeric xmlns:ix='{ns}' name='dei:EntityFilerCategory' contextRef='c' "
        f"format='ixt-sec:entityfilercategoryen'>Large accelerated filer</ix:nonNumeric>"
    )
    assert mod._ix_value(elem, "Large accelerated filer") == "Large accelerated filer"


def test_a_fixed_zero_format_is_zero() -> None:
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    elem = ET.fromstring(
        f"<ix:nonFraction xmlns:ix='{ns}' name='us-gaap:X' contextRef='c' "
        f"format='ixt:fixed-zero'>-</ix:nonFraction>"
    )
    assert mod._ix_value(elem, "-") == "0"


def test_an_unknown_format_is_reported_not_guessed() -> None:
    """A format this reader does not implement must stay as text so the diff sees it."""
    mod = _load_script()
    import xml.etree.ElementTree as ET

    ns = "http://www.xbrl.org/2013/inlineXBRL"
    elem = ET.fromstring(
        f"<ix:nonFraction xmlns:ix='{ns}' name='us-gaap:X' contextRef='c' "
        f"format='ixt:numwordsen'>one hundred</ix:nonFraction>"
    )
    assert mod._ix_value(elem, "one hundred") == "one hundred"


def test_the_custom_reader_resolves_context_dates_and_dimensions() -> None:
    """Without this the diff compares an empty date on the custom side and matches nothing.

    Measured on the fixture: all 858 facts carry an end date, 434 carry dimensions.
    """
    mod = _load_script()
    with zipfile.ZipFile(_FIXTURE) as z:
        with z.open("aapl-20260627.htm") as fh:
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=".htm", delete=False) as tmp:
                tmp.write(fh.read())
                path = pathlib.Path(tmp.name)
    try:
        facts_out = mod._custom_path_facts(path)
    finally:
        path.unlink(missing_ok=True)
    assert all(f["context_end_date"] for f in facts_out), "a fact with no date cannot be diffed"
    # 442 = the 434 explicit-dimension facts + 8 typed-member ones (R542 read the typed
    # value where Arelle's memberQname is None; it was 434 before that fix)
    assert sum(1 for f in facts_out if f["dimensions"]) == 442


def test_the_custom_reader_yields_the_five_diff_fields() -> None:
    """The reader must produce what `diff_fact_sets` consumes -- the same five fields."""
    mod = _load_script()
    with zipfile.ZipFile(_FIXTURE) as z:
        with z.open("aapl-20260627.htm") as fh:
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=".htm", delete=False) as tmp:
                tmp.write(fh.read())
                path = pathlib.Path(tmp.name)
    try:
        one = mod._custom_path_facts(path)[0]
    finally:
        path.unlink(missing_ok=True)
    for key in ("qname", "value", "unit", "context_end_date", "dimensions"):
        assert key in one, f"the custom reader drops {key}, which the diff needs"


# ---------------------------------------------------------------------------
# 5. Clause 12: the honesty rule can fail
# ---------------------------------------------------------------------------


def test_the_clean_rule_can_fail() -> None:
    """Prove `is_clean` would say clean for a report with no mismatches at all."""
    r = diff_fact_sets([_fact()], [_fact()])
    assert r.is_clean
    # and flipping just the bucket of one row flips is_clean
    r2 = diff_fact_sets([_fact()], [])
    assert not r2.is_clean
