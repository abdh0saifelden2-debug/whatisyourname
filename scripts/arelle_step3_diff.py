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
        out[cid] = (start_date, end_date, dims)
    return out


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
    out: list[dict] = []
    for elem in root.iter():
        if _localname(elem.tag) not in (_IX_NON_FRACTION, _IX_NON_NUMERIC):
            continue
        qname = elem.get("name") or ""
        text = "".join(elem.itertext()).strip()
        if not text:
            continue
        start_date, end_date, dims = contexts.get(elem.get("contextRef") or "", ("", "", {}))
        out.append(
            {
                "qname": qname if ":" in qname else f"us-gaap:{qname}",
                "value": text,
                "unit": elem.get("unitRef") or "",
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
