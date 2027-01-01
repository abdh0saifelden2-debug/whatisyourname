"""R539: the Step 3 diff, RUN — on CI where arelle is installed.

`plans/arelle-us-xbrl-migration-plan.md` Step 3: extract the same filing's facts twice
(current path vs Arelle), diff, and classify every mismatch. The harness
(`operator1/clients/arelle_diff.py`) and the driver (`scripts/arelle_step3_diff.py`) are
covered by unit contracts that run here without Arelle. THIS file is the run itself: it
needs arelle-release installed AND a network connection (the fixture's schema imports 8
external taxonomies), so it is gated like the other end-to-end tests and executes on CI.

What it asserts -- deliberately NOT "the diff is clean":

* the Arelle side loaded and produced facts (>500; measured 858 in the document);
* the diff RAN over both sides and matched something (>0), proving the two sides are
  comparable at all;
* every bucket the report names is printed, so the CI log carries the diff report Step 3
  requires ("the diff report is committed, every mismatch classified, none left TBD").

The classification of the remaining mismatches is a human judgement per row, which is why
the counts are printed rather than asserted to zero: a test that asserted a clean diff would
either fail forever or force the harness to lie. `DiffReport.is_clean` is False while any
row is unclassified, and that is the honest signal.
"""

from __future__ import annotations

import importlib.util
import pathlib

import pytest

from operator1.clients.arelle_diff import diff_fact_sets

_FIXTURE = (
    pathlib.Path(__file__).resolve().parent / "fixtures" / "arelle" / "aapl-20260627-xbrl.zip"
)
_SCRIPT = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "arelle_step3_diff.py"

try:  # pragma: no cover - depends on the environment
    import arelle  # noqa: F401

    _ARRELLE_INSTALLED = True
except ImportError:  # pragma: no cover
    _ARRELLE_INSTALLED = False

_NEED = (
    "arelle-release installed AND a network connection (the fixture imports 8 external taxonomies)"
)


def _have_arelle_and_network() -> bool:
    if not _ARRELLE_INSTALLED:
        return False
    try:
        from tests.live_helpers import NETWORK_OK

        return bool(NETWORK_OK)
    except Exception:  # pragma: no cover
        return False


def _load_script():
    spec = importlib.util.spec_from_file_location("arelle_step3_diff", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _tally(report) -> list[tuple[str, str, int]]:
    """(kind, bucket, count) for every mismatch -- shared by the text and the JSON."""
    tally: dict[tuple[str, str], int] = {}
    for m in report.mismatches:
        tally[(m.kind, m.bucket)] = tally.get((m.kind, m.bucket), 0) + 1
    return sorted((k[0], k[1], v) for k, v in tally.items())


def _report_lines(report, custom_side, arelle_side) -> list[str]:
    """The Step 3 diff report as text -- ONE place that renders it."""
    lines = [
        "STEP 3 DIFF REPORT",
        f"  custom facts : {len(custom_side)}",
        f"  arelle facts : {len(arelle_side)}",
        f"  counts       : {report.counts()}",
        f"  clean        : {report.is_clean}",
    ]
    lines.extend(
        f"    {mismatch.kind} {mismatch.bucket} {mismatch.key[:4]}"
        for mismatch in report.mismatches[:25]
    )

    # R545 -- the first report printed only 25 of 68 mismatches, so the log could not
    # support a COMPLETE classification (Step 3 requires every row judged). A full tally by
    # (kind, bucket) plus every distinct concept name makes the log sufficient.
    lines.append("  --- full tally (kind, bucket -> count) ---")
    lines.extend(
        f"    {kind} {bucket} x{count}"
        for kind, bucket, count in sorted(_tally(report), key=lambda row: -row[2])
    )
    concepts = sorted({m.key[0] for m in report.mismatches})
    lines.append(f"  --- {len(concepts)} distinct concepts in mismatches ---")
    lines.extend(f"    {c}" for c in concepts)
    return lines


@pytest.mark.skipif(not _have_arelle_and_network(), reason=_NEED)
def test_the_step3_diff_runs_against_real_arelle(tmp_path) -> None:  # pragma: no cover
    import json
    import warnings
    import zipfile

    from operator1.clients.arelle_facts import facts, load_filing

    with zipfile.ZipFile(_FIXTURE) as z:
        z.extractall(tmp_path)
    htm = tmp_path / "aapl-20260627.htm"

    model = load_filing(htm, cache_directory=tmp_path / "cache", offline=False)
    arelle_side = facts(model, filing_id="step3")

    mod = _load_script()
    custom_side = mod._custom_path_facts(htm)

    report = diff_fact_sets(custom_side, arelle_side)

    # R540 -- the report must actually REACH the CI log. `print` + capsys does not: pytest
    # captures it, the junit XML carries no <system-out>, and the log showed nothing. Two
    # channels that do survive: a WARNING (the pytest warnings summary is in the log) and a
    # JSON file under the artifact directory.
    lines = _report_lines(report, custom_side, arelle_side)
    warnings.warn("\n".join(lines), stacklevel=1)

    tally_items = _tally(report)

    artifact = (
        pathlib.Path(__file__).resolve().parent.parent / "artifacts" / "step3_diff_report.json"
    )
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text(
        json.dumps(
            {
                "custom_facts": len(custom_side),
                "arelle_facts": len(arelle_side),
                "counts": report.counts(),
                "clean": report.is_clean,
                # every mismatch, not a capped sample: Step 3 has to judge each row
                "mismatches": [
                    {"kind": m.kind, "bucket": m.bucket, "key": list(m.key[:4])}
                    for m in report.mismatches
                ],
                "tally": {f"{kind}|{bucket}": count for kind, bucket, count in tally_items},
            },
            indent=2,
        )
    )

    assert len(arelle_side) > 500, "the Arelle side did not load the filing"
    assert len(custom_side) > 500, "the custom reader did not read the filing"
    assert report.matched > 0, "the two sides are not comparable at all -- key mismatch"
    assert artifact.exists(), "the diff report was not written"

    # report.mismatches may be non-empty: each row is classified by hand on top of these
    # buckets. `is_clean` says so honestly rather than the test forcing a clean reading.
    assert report.is_clean or report.unclassified, (
        "a report is clean OR carries unclassified rows -- never neither"
    )
