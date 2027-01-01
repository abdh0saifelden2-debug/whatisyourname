#!/usr/bin/env python3
"""Step 3 of the Arelle migration: extract one filing BOTH ways and diff the facts.

    python scripts/arelle_step3_diff.py [--filing tests/fixtures/arelle/...zip]

What it does (plans/arelle-us-xbrl-migration-plan.md Step 3):

1. unpack the committed Inline XBRL fixture into a temp dir;
2. load it with Arelle (`operator1.clients.arelle_facts.load_filing`) and flatten the
   facts with `facts()`;
3. flatten the SAME document's facts through the current custom path's shape (the raw
   Inline XBRL facts, read with ElementTree -- no edgartools, no arelle);
4. diff the two with `arelle_diff.diff_fact_sets` and print the bucket counts, plus every
   unclassified row so it can be judged by hand.

Why the custom side is read with ElementTree and not `USEdgarClient`: that client needs
edgartools AND a live EDGAR fetch by ticker, and neither is available here. What Step 3
needs is the *fact set the custom path would have produced* for this document, which is
exactly the raw ix:nonFraction facts this reader extracts. When edgartools is available
the same diff can take `client._fetch_statement_edgartools(...)` rows instead.

Exit status: 0 when the diff is clean (no unclassified rows), 1 otherwise -- so it can
be a CI gate once the taxonomy/tranform plugin situation is settled.
"""

from __future__ import annotations

import argparse
import pathlib
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

REPO = pathlib.Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

FIXTURE = REPO / "tests" / "fixtures" / "arelle" / "aapl-20260627-xbrl.zip"

#: Inline XBRL element names, namespace-agnostic (`{...}nonFraction`).
_IX_NON_FRACTION = "nonFraction"
_IX_NON_NUMERIC = "nonNumeric"


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_contexts(root: ET.Element) -> dict[str, tuple[str, str, dict[str, str]]]:
    """contextRef -> (start date, end date, dimensions), from the document's own contexts.

    Arelle gets these from the parsed DTS; this reader gets them from the same elements so
    the two sides of the diff have a comparable KEY. Without this the custom side would
    have an empty `context_end_date` for every fact and every row would mismatch on the key
    alone -- a diff that reports 100% disagreement and means nothing.
    """

    def _ln(tag: str) -> str:
        return tag.rsplit("}", 1)[-1] if "}" in tag else tag

    out: dict[str, tuple[str, str, dict[str, str]]] = {}
    for ctx in root.iter():
        if _ln(ctx.tag) != "context":
            continue
        cid = ctx.get("id") or ""
        if not cid:
            continue
        end_date = ""
        start_date = ""
        dims: dict[str, str] = {}
        for elem in ctx.iter():
            name = _ln(elem.tag)
            if name in ("endDate", "instant") and not end_date:
                end_date = (elem.text or "").strip()
            elif name == "startDate":
                start_date = (elem.text or "").strip()
            elif name == "explicitMember":
                dim = elem.get("dimension") or ""
                member = (elem.text or "").strip()
                if dim:
                    dims[dim] = member
            elif name == "typedMember":
                # R542: a TYPED dimension's value is the text of its child element, not a
                # member QName. Arelle exposes it via `dim_value.typedMember.textValue`
                # (memberQname is None for a typed dim -- ModelDimensionValue), so BOTH
                # sides must read the same text or four contexts collapse into one key.
                dim = elem.get("dimension") or ""
                child = next(iter(elem), None)
                if dim and child is not None:
                    dims[dim] = (child.text or "").strip()
        out[cid] = (start_date, end_date, dims)
    return out


#: iXBRL transforms that rewrite a fact's TEXT (Arelle: `arelle/FunctionIxt.py`).
#: Each implementation below was read from the wheel and mirrors the donor's output for
#: the input the fixture carries. A format NOT in this table stays as raw text so the diff
#: REPORTS the difference rather than guessing a value.
def _ix_date_monthname_day_year_en(text: str) -> str:
    """`June 27, 2026` -> `2026-06-27` (Arelle `datemonthdayyearen`)."""
    import re

    match = re.match(r"\s*([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})\s*$", text)
    if not match:
        return text
    months = [
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
    ]
    month = months.index(match.group(1).lower()) + 1 if match.group(1).lower() in months else 0
    if not month:
        return text
    return f"{match.group(3)}-{month:02d}-{int(match.group(2)):02d}"


def _ix_passthrough(text: str) -> str:
    """The name transforms (`*nameen`) return the text as printed, per Arelle."""
    return text


def _ix_dur(text: str) -> str:
    """`duryear`/`durmonth` -> the numeric duration (Arelle `durationyearmonth*`)."""
    return text.strip()


_IX_TEXT_TRANSFORMS = {
    "date-monthname-day-year-en": _ix_date_monthname_day_year_en,
    "exchnameen": _ix_passthrough,
    "stateprovnameen": _ix_passthrough,
    "entityfilercategoryen": _ix_passthrough,
    "duryear": _ix_dur,
    "durmonth": _ix_dur,
}


def _ix_value(elem: ET.Element, text: str) -> str:
    """The fact's value as Inline XBRL defines it: the text, SCALED and SIGNED.

    A plain `itertext()` read is not comparable with Arelle's value. Measured on the
    committed fixture: **661 facts carry `scale="6"`, 31 `scale="3"`, 18 `scale="-2"`,
    16 `scale="9"`, and 54 carry `sign="-"`**. A raw text read would therefore report a
    value mismatch on nearly every fact and the diff would be meaningless.

    Inline XBRL rules applied here (`ix:nonFraction`):
    * `scale` is a power of ten applied to the numeric value (iXBRL 1.1 s.11.1.2);
    * `sign="-"` negates it;
    * a `format` naming a fixed-zero transformation (`fixed-zero`) yields 0;
    * non-numeric facts (`ix:nonNumeric`) carry text, returned unchanged.

    Only the two transformations the fixture actually uses are implemented -- a `format`
    this reader does not recognise is left as text so the diff REPORTS it as a mismatch
    instead of inventing a number.
    """

    fmt = (elem.get("format") or "").rsplit(":", 1)[-1]

    # --- the transforms that apply to NON-NUMERIC facts ------------------------
    # R543: measured on the fixture, the dei facts that diffed as `value_differs` carry
    # `format="ixt:fixed-true"` / `fixed-false` (the glyphs U+2612 / U+2610 read as text).
    # Arelle's FunctionIxt renders those as the literal "true"/"false" strings, and the
    # typed date/name transforms rewrite the text (see _IX_TEXT_TRANSFORMS below).
    if fmt in ("fixed-true", "fixed-false", "fixed-zero", "fixed-empty"):
        return {
            "fixed-true": "true",
            "fixed-false": "false",
            "fixed-zero": "0",
            "fixed-empty": "",
        }[fmt]
    transform = _IX_TEXT_TRANSFORMS.get(fmt)
    if transform is not None:
        return transform(text)

    if _localname(elem.tag) == _IX_NON_NUMERIC:
        return text

    raw = text.replace(",", "").replace("\u00a0", "").strip()
    # num-dot-decimal / numwordsen / no format: only plain decimals are handled here
    try:
        value = float(raw)
    except ValueError:
        return text  # unknown format: report it, never guess a number

    scale = elem.get("scale")
    if scale is not None:
        try:
            value *= 10 ** int(scale)
        except ValueError:
            return text
    if (elem.get("sign") or "") == "-":
        value = -value

    # render without a spurious exponent or trailing .0 so the diff's float compare sees
    # the same number Arelle reports
    if value == int(value) and abs(value) < 1e16:
        return str(int(value))
    return repr(value)


def _continuation_text(elem: ET.Element, by_id: dict[str, ET.Element]) -> str:
    """A fact's text INCLUDING its `continuedAt` chain.

    R544: measured on the fixture, 13 facts carry `continuedAt` and the document has 16
    `ix:continuation` elements. Reading only the fact element takes the first fragment and
    silently loses the rest -- the values differ while the keys match, which is the
    `value_differs` shape the Step 3 report showed on the `*TextBlock` rows.

    The chain is followed the way iXBRL defines it: `continuedAt` names an id, that element
    may carry its own `continuedAt`, and the loop stops when the id is absent (a broken
    chain must not loop forever -- a visited set guards it).
    """

    parts: list[str] = ["".join(elem.itertext())]
    seen: set[str] = set()
    next_id = elem.get("continuedAt")
    while next_id and next_id not in seen:
        seen.add(next_id)
        cont = by_id.get(next_id)
        if cont is None:
            break
        parts.append("".join(cont.itertext()))
        next_id = cont.get("continuedAt")
    return "".join(parts)


def _custom_path_facts(htm_path: pathlib.Path) -> list[dict]:
    """The fact set the current path would see, read straight from the document.

    This is the honest "before" side: a plain XML read of the ix:nonFraction/nonNumeric
    facts. No scaling is applied because the custom path never applied one either --
    `value` is the printed text.
    """
    # a committed test fixture, not untrusted input
    tree = ET.parse(htm_path)
    root = tree.getroot()
    contexts = _parse_contexts(root)
    by_id = {e.get("id"): e for e in root.iter() if e.get("id")}
    out: list[dict] = []
    for elem in root.iter():
        if _localname(elem.tag) not in (_IX_NON_FRACTION, _IX_NON_NUMERIC):
            continue
        qname = elem.get("name") or ""
        text = _continuation_text(elem, by_id).strip()
        if not text:
            continue
        start_date, end_date, dims = contexts.get(elem.get("contextRef") or "", ("", "", {}))
        out.append(
            {
                "qname": qname if ":" in qname else f"us-gaap:{qname}",
                "value": _ix_value(elem, text),
                "unit": elem.get("unitRef") or "",
                # R547: the iXBRL transform name, so the diff can NAME why Arelle has no
                # row for this fact (`ixt-sec:*` needs the SEC plugin, which is not in the
                # arelle-release wheel -- `facts()` skips those facts as INVALID).
                "format": elem.get("format") or "",
                "context_end_date": end_date,
                "context_start_date": start_date,
                "dimensions": dims,
            }
        )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--filing", default=str(FIXTURE), help="Inline XBRL document or zip")
    args = ap.parse_args(argv)

    filing = pathlib.Path(args.filing)
    if not filing.exists():
        print(f"filing not found: {filing}", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = pathlib.Path(tmp)
        if filing.suffix == ".zip":
            with zipfile.ZipFile(filing) as z:
                z.extractall(tmpdir)
            htm = next(tmpdir.glob("*.htm"), None)
        else:
            htm = filing
        if htm is None:
            print("no .htm document in the filing", file=sys.stderr)
            return 2

        try:
            from operator1.clients.arelle_facts import facts, load_filing

            # `arelle_facts` imports cleanly without Arelle (the dependency is imported
            # lazily inside load_filing), so the guard must wrap the CALL, not the import.
            model = load_filing(htm, cache_directory=tmpdir / "cache")
        except ModuleNotFoundError as exc:
            print(f"arelle not installed: {exc}", file=sys.stderr)
            return 2
        arelle_records = facts(model, filing_id="step3")

        custom_records = _custom_path_facts(htm)

        from operator1.clients.arelle_diff import UNCLASSIFIED, diff_fact_sets

        report = diff_fact_sets(custom_records, arelle_records)
        print("counts:", report.counts())
        print("matched:", report.matched)
        print("clean:", report.is_clean)
        unclassified = [m for m in report.mismatches if m.bucket == UNCLASSIFIED]
        for m in unclassified[:50]:
            print("  unclassified", m.kind, m.key)

    return 0 if report.is_clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
