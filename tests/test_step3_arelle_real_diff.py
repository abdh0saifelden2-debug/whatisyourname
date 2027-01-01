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


@pytest.mark.skipif(not _have_arelle_and_network(), reason=_NEED)
def test_the_step3_diff_runs_against_real_arelle(tmp_path, capsys) -> None:  # pragma: no cover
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

    # The report itself goes to the CI log: Step 3 requires the diff to be recorded.
    print("STEP 3 DIFF REPORT")
    print("  custom facts :", len(custom_side))
    print("  arelle facts :", len(arelle_side))
    print("  counts       :", report.counts())
    print("  clean        :", report.is_clean)
    for mismatch in report.mismatches[:25]:
        print("   ", mismatch.kind, mismatch.bucket, mismatch.key[:4])

    assert len(arelle_side) > 500, "the Arelle side did not load the filing"
    assert len(custom_side) > 500, "the custom reader did not read the filing"
    assert report.matched > 0, "the two sides are not comparable at all -- key mismatch"

    captured = capsys.readouterr()
    assert "STEP 3 DIFF REPORT" in captured.out

    # report.mismatches may be non-empty: each row is classified by hand on top of these
    # buckets. `is_clean` says so honestly rather than the test forcing a clean reading.
    assert report.is_clean or report.unclassified, (
        "a report is clean OR carries unclassified rows -- never neither"
    )
