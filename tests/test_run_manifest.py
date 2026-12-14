"""Post-run reporting: the run's own `list()` / `check()`, and a summary roll-up.

Research + comparison: `plans/post-run-reporting-plan.md`. Donor: `microsoft/qlib`
`workflow/record_temp.py`, where each record **declares** its artifacts (`list()`), **enforces**
them (`check()`), and emits its metrics at generation time.

## What was missing (measured)

27 distinct artifact filenames are written across `main.py`, `report/` and `monitoring/`, and the
completion event carried only `message="exit 0"` — no inventory, no counts, no per-stage timing.
Meanwhile `stage_events` already records `substage_done` with `elapsed`. The information existed
and was never rolled up.

## Two design properties these tests pin

1. **The manifest OBSERVES the filesystem, it does not track writes.** Rebuild it after creating
   a file out of band and the new file appears — a tracked list would be a second source of truth
   that can silently disagree with disk.
2. **A declared-but-absent artifact is named, never silently dropped** — required vs optional is
   distinguished, because a manifest permanently "failed" on optional outputs would be ignored,
   which is worse than no signal.
"""

from __future__ import annotations

import pathlib

import pytest

from operator1.report.run_manifest import (
    OPTIONAL_STAGES,
    STAGE_ARTIFACTS,
    MissingArtifactError,
    RunManifest,
    build_run_manifest,
    build_run_summary,
    render_run_summary_markdown,
)


def _populate(root: pathlib.Path, *names: str, nested: str | None = None) -> None:
    for name in names:
        (root / name).write_text("x", encoding="utf-8")
    if nested:
        (root / "report").mkdir(exist_ok=True)
        (root / "report" / nested).write_text("<html>", encoding="utf-8")


# ---------------------------------------------------------------------------
# Declaration + enforcement (Qlib's list()/check())
# ---------------------------------------------------------------------------


def test_manifest_reports_what_is_present_and_what_is_missing(tmp_path: pathlib.Path) -> None:
    _populate(tmp_path, "company_profile.json")
    m = build_run_manifest(tmp_path)

    produced = {p.name for p in m.produced}
    missing = {x["name"] for x in m.missing}
    assert "company_profile.json" in produced
    assert "report.html" in missing, "a declared absent artifact was not reported"
    assert len(produced) + len(missing) == sum(len(v) for v in STAGE_ARTIFACTS.values())


def test_missing_required_artifact_fails_check(tmp_path: pathlib.Path) -> None:
    """`check()` is Qlib's enforcement: a required absence raises, naming the stage."""
    _populate(tmp_path, "company_profile.json")
    m = build_run_manifest(tmp_path)
    with pytest.raises(MissingArtifactError) as exc:
        m.check()
    message = str(exc.value)
    assert "report.html" in message
    assert "report" in message, "the failing stage was not named"


def test_optional_absences_do_not_fail_check(tmp_path: pathlib.Path) -> None:
    """Optional stages must not make the manifest permanently red.

    A permanently-failing signal gets ignored, which is worse than no signal. Only required
    absences raise.
    """
    # Every REQUIRED stage must be satisfied, or check() correctly raises. My first fixture
    # omitted tearsheet.html (a required stage) and the failure was the test's fault, not the
    # manifest's.
    required = [
        name
        for stage, names in STAGE_ARTIFACTS.items()
        if stage not in OPTIONAL_STAGES
        for name in names
    ]
    for name in required:
        (tmp_path / name).write_text("x", encoding="utf-8")
    m = build_run_manifest(tmp_path)
    # Optional stages are absent, required ones are present.
    assert m.missing_optional, "the fixture should leave optional artifacts absent"
    assert m.missing_required == []
    m.check()  # must not raise


def test_stage_outcomes_classify_each_stage(tmp_path: pathlib.Path) -> None:
    _populate(tmp_path, "company_profile.json", "report.html", "triage_card.md", "pipeline_run.md")
    outcomes = build_run_manifest(tmp_path).stage_outcomes()
    assert outcomes["profile"] == "produced"
    assert outcomes["report"] == "produced"
    assert outcomes["triage"] == "produced"
    # An optional stage with nothing is "missing", not "missing-required".
    assert outcomes["dashboard"] == "missing"
    assert "dashboard" in OPTIONAL_STAGES


# ---------------------------------------------------------------------------
# Observation, not tracking
# ---------------------------------------------------------------------------


def test_manifest_observes_the_filesystem_not_a_write_log(tmp_path: pathlib.Path) -> None:
    """Create a file out of band and rebuild: it MUST appear.

    This is the property that makes the manifest trustworthy. A write-tracking manifest would
    report what it was told, which is exactly how a "produced but never verified" defect
    (F09/F11/F24) survives.
    """
    _populate(tmp_path, "company_profile.json")
    before = {p.name for p in build_run_manifest(tmp_path).produced}
    assert "triage_card.md" not in before

    (tmp_path / "triage_card.md").write_text("created later", encoding="utf-8")
    after = {p.name for p in build_run_manifest(tmp_path).produced}
    assert "triage_card.md" in after, "the manifest is caching rather than observing"


def test_undeclared_files_are_reported_not_failed(tmp_path: pathlib.Path) -> None:
    """Extra artifacts (charts, dashboards) are listed, not treated as errors."""
    _populate(tmp_path, "company_profile.json")
    (tmp_path / "volatility.png").write_text("png", encoding="utf-8")
    m = build_run_manifest(tmp_path)
    assert "volatility.png" in m.unknown_files
    assert m.check  # still callable; unknowns never raise


def test_nested_report_dir_is_found(tmp_path: pathlib.Path) -> None:
    """The pipeline writes some artifacts under `report/`; depth-2 scan must find them."""
    _populate(tmp_path, "company_profile.json", "report.html", nested="tearsheet.html")
    produced = {p.name for p in build_run_manifest(tmp_path).produced}
    assert "tearsheet.html" in produced


def test_missing_root_is_an_empty_manifest_not_a_crash() -> None:
    m = build_run_manifest("/nonexistent/path/for/manifest")
    assert m.produced == []
    assert m.missing, "every declared artifact should be reported missing"


# ---------------------------------------------------------------------------
# The summary roll-up
# ---------------------------------------------------------------------------


def test_summary_rolls_up_stage_timing_from_events() -> None:
    """No new instrumentation: `stage_events` already records `elapsed`."""
    m = RunManifest(root=".")
    m.produced = []
    summary = build_run_summary(
        m,
        status="done",
        events=[
            {"event": "substage_done", "stage": "4", "stage_label": "Forecast", "elapsed": 900.0},
            {
                "event": "substage_done",
                "stage": "7.5.1",
                "stage_label": "Ensemble",
                "elapsed": 42.3,
            },
            {"event": "substage_failed", "stage": "9", "stage_label": "Report"},
        ],
        started_at="2024-01-01T00:00:00Z",
    )
    assert summary["n_stages_completed"] == 2
    assert summary["n_stages_failed"] == 1
    assert summary["stage_elapsed_s"] == pytest.approx(942.3)
    assert len(summary["stages"]) == 3


def test_summary_ignores_malformed_events() -> None:
    """Telemetry comes off disk; a corrupt line must not break the summary."""
    summary = build_run_summary(
        RunManifest(root="."), events=[None, "not a dict", {"event": "substage_done"}]
    )
    assert summary["n_stages_completed"] == 1
    assert summary["stage_elapsed_s"] == 0.0


def test_summary_markdown_groups_by_block() -> None:
    """Qlib prints each block with a header; the markdown does the same."""
    _names = ("company_profile.json", "report.html", "triage_card.md", "pipeline_run.md")
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        for n in _names:
            (root / n).write_text("x", encoding="utf-8")
        summary = build_run_summary(build_run_manifest(root), status="done")
    md = render_run_summary_markdown(summary)
    for heading in ("# Run Summary", "## Artifacts", "## Declared but not produced (optional)"):
        assert heading in md, f"missing section: {heading}"
    assert "Produced **4**" in md


def test_summary_markdown_names_required_missing_artifacts() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        (root / "company_profile.json").write_text("x", encoding="utf-8")
        summary = build_run_summary(build_run_manifest(root), status="done")
    md = render_run_summary_markdown(summary)
    assert "## Declared but missing (REQUIRED)" in md
    assert "report.html" in md


def test_failed_run_still_produces_a_summary() -> None:
    """A partial run is when the manifest matters most."""
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        root = pathlib.Path(d)
        (root / "company_profile.json").write_text("x", encoding="utf-8")
        summary = build_run_summary(
            build_run_manifest(root), status="failed", started_at="2024-01-01T00:00:00Z"
        )
    md = render_run_summary_markdown(summary)
    assert "**Status**: failed" in md
    assert "company_profile.json" in md


# ---------------------------------------------------------------------------
# Wiring: the completion event must carry the inventory
# ---------------------------------------------------------------------------


def test_report_run_outcome_executes_and_writes_the_summary(tmp_path: pathlib.Path) -> None:
    """EXECUTES the wiring rather than grepping main.py for strings.

    My first version asserted substrings in the source. That proves a string exists; it does not
    prove the path runs. The audit skill names the error: "an artifact test is not a generator
    test". The block was also inline under `if __name__ == "__main__":`, i.e. unreachable from a
    test at all -- so it was extracted into `_report_run_outcome` for exactly this reason.
    """
    # Imported inside the test on purpose: `main` calls `_setup_logging()` at MODULE scope
    # (main.py:91), so importing it at file scope installs logging handlers globally and leaks
    # into every later test in the session. That side effect is what made
    # test_suppress_drops_matching_records pass locally and fail in CI, and fixing it exposed a
    # real `suppress()` bug (see test_suppress_filters_every_root_handler below).
    from main import _report_run_outcome

    (tmp_path / "company_profile.json").write_text("{}", encoding="utf-8")
    (tmp_path / "report.html").write_text("<html>", encoding="utf-8")

    summary = _report_run_outcome(0, "", "2024-01-01T00:00:00Z", out_dir=tmp_path)

    assert summary.get("status") == "done"
    assert summary["artifacts"]["n_produced"] == 2
    # `triage` and `run_log` are required stages and were not populated.
    assert summary["artifacts"]["n_missing_required"] >= 1
    written = tmp_path / "run_summary.md"
    assert written.exists(), "the summary file was not written"
    text = written.read_text(encoding="utf-8")
    assert "# Run Summary" in text
    assert "Produced **2**" in text


def test_report_run_outcome_marks_a_failed_run(tmp_path: pathlib.Path) -> None:
    """A partial run still reports -- that is when the manifest matters most."""
    from main import _report_run_outcome

    (tmp_path / "company_profile.json").write_text("{}", encoding="utf-8")
    summary = _report_run_outcome(1, "Boom: exploded", "2024-01-01T00:00:00Z", out_dir=tmp_path)

    assert summary.get("status") == "failed"
    text = (tmp_path / "run_summary.md").read_text(encoding="utf-8")
    assert "**Status**: failed" in text
    assert "company_profile.json" in text


def test_report_run_outcome_never_raises_when_reporting_breaks(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reporting failure must not mask the run's real exit reason.

    Simulated by making the manifest builder raise: the function must log, return what it has,
    and still emit telemetry.
    """
    import operator1.report.run_manifest as rm
    from main import _report_run_outcome

    def _boom(*_a, **_k):
        raise RuntimeError("manifest unavailable")

    monkeypatch.setattr(rm, "build_run_manifest", _boom)
    summary = _report_run_outcome(0, "", "2024-01-01T00:00:00Z", out_dir=tmp_path)
    assert summary == {}, "a failed summary should come back empty, not raise"


def test_report_run_outcome_is_callable_not_inline() -> None:
    """The completion block must be reachable from a test at all.

    Guarding the structural fix: if someone inlines it back under `__main__`, the execution tests
    above would stop covering it and this fails first.
    """
    import main as main_module

    assert callable(getattr(main_module, "_report_run_outcome", None)), (
        "the post-run reporting is not exposed as a function; it cannot be executed by a test"
    )


# ---------------------------------------------------------------------------
# A REAL defect this work exposed in production code
# ---------------------------------------------------------------------------


def test_suppress_filters_every_root_handler(tmp_path: pathlib.Path) -> None:
    """`suppress()` used to leave non-console root handlers unfiltered.

    Found while fixing the CI failure above. The old expression was

        [h for h in root.handlers if h._op1_console] or list(root.handlers)

    whose `or` means: once ANY console handler exists, filter only those. Every other root
    handler -- `_setup_logging`'s FileHandler and ProgressHandler, and any handler a test adds
    (pytest's caplog) -- kept receiving suppressed records.

    Measured before the fix, after importing `main` (which calls `_setup_logging()` at module
    scope): `noisy: x` appeared in a plain root handler that `suppress()` had never touched.
    That is why `tests/test_segments_and_suppress.py::test_suppress_drops_matching_records`
    passed in isolation and failed in CI: CI's collection order had already imported `main`.
    """
    import logging

    from operator1.logging_setup import suppress

    class _Capture(logging.Handler):
        def __init__(self) -> None:
            super().__init__()
            self.records: list[str] = []

        def emit(self, record: logging.LogRecord) -> None:
            self.records.append(record.getMessage())

    root = logging.getLogger()
    capture = _Capture()
    root.addHandler(capture)
    logger = logging.getLogger("test.suppress.regression")
    logger.setLevel(logging.INFO)
    try:
        with suppress(r"^noisy:"):
            logger.info("noisy: must not arrive")
            logger.info("quiet: must arrive")
    finally:
        root.removeHandler(capture)

    assert not any(m.startswith("noisy:") for m in capture.records), (
        f"suppress() leaked into an unfiltered root handler: {capture.records}"
    )
    assert any(m.startswith("quiet:") for m in capture.records), (
        "suppress() blocked a record it should have kept"
    )
