"""R34: the step-health chain had a consumer and no producer.

The defect
----------
R30 wired the monitoring arrangement *consumer-first*:

    RunManifest.step_health  ->  step_health_summary()  ->  build_run_summary(...)
        ->  the `## Step health` markdown section

and threaded a ``step_health=`` keyword through ``_report_run_outcome``. Measured at fix time:
that function has exactly **one** production caller (``main.py``'s ``__main__`` block) and it
passed **three positional arguments** -- never ``step_health``. So ``manifest.step_health`` was
always ``{}`` and every real run printed *"Not recorded"*.

Compounding it: ``run_steps`` has **zero** production callers. ``main()`` calls the 17 pipeline
steps by hand at 17 sequential sites (order measured to be exactly ``MAIN_PIPELINE_ORDER``), so
no ``StepMonitor`` was ever constructed either. The arrangement's stated purpose -- a failure
that is *seen*, named and actionable -- was unreachable in production, while the report actively
announced that nothing was recorded.

The fix, and why it is shaped this way
--------------------------------------
``SiteRecorder`` collects outcomes from the sites that already decide them. It is deliberately
NOT a ``StepMonitor`` subclass: a ``StepMonitor`` is driven by the spine, whereas these sites
report only what they know. Both produce the same ``as_dict()`` shape, so the reporter cannot
tell them apart -- which is the property asserted by a test, because a second shape is how a
"one policy" claim quietly becomes two.

What this file holds still
--------------------------
1. The recorder's shape is interchangeable with ``StepMonitor`` (so the consumer needs no branch).
2. The recorder cannot raise, even given nonsense -- an accounting hook that can break the run it
   reports on is worse than no hook.
3. Tolerated classification comes from the DECLARED set, not from the site's opinion (the
   18-hand-written-decisions defect the arrangement exists to remove).
4. The real chain renders a real value: recorder -> manifest -> summary -> markdown.
5. Every pipeline step is recorded exactly once when the sites run -- including the failure.

Deliberately not asserted: that ``main()`` was executed end to end (it needs network/LLM access).
The chain is exercised from the recorder outwards, and the *call* wiring is checked structurally.
"""

from __future__ import annotations

import ast
from pathlib import Path

from operator1.features.steps import MAIN_PIPELINE_ORDER, PIPELINE_TOLERATED
from operator1.monitoring.step_monitor import SiteRecorder, StepMonitor

_MAIN_PY = Path(__file__).resolve().parents[1] / "main.py"


# ---------------------------------------------------------------------------
# 1. One shape, so the consumer needs no second branch
# ---------------------------------------------------------------------------


def test_as_dict_matches_StepMonitor_exactly() -> None:
    rec = SiteRecorder(PIPELINE_TOLERATED)
    rec.record("compute_x", ok=True)
    assert sorted(rec.as_dict()) == sorted(StepMonitor().as_dict())


def test_the_counts_are_the_same_ones_the_report_reads() -> None:
    rec = SiteRecorder(PIPELINE_TOLERATED)
    rec.record("compute_a", ok=True)
    rec.record("compute_b", ok=False, exc=ValueError("x"))  # in PIPELINE_TOLERATED? no
    rec.record("compute_cross_asset_signals", ok=False, exc=ValueError("x"))  # tolerated
    counters = rec.as_dict()["counters"]
    assert counters["steps_run"] == 3
    assert counters["steps_failed"] == 2
    assert counters["steps_tolerated"] == 1


# ---------------------------------------------------------------------------
# 2. It cannot break the run it reports on
# ---------------------------------------------------------------------------


def test_record_survives_hostile_VALUES() -> None:
    """Nonsense values must not propagate. A wrong KEYWORD is a programming error and may raise
    (that is normal Python); what must never happen is a bad *value* taking down the run."""
    rec = SiteRecorder(PIPELINE_TOLERATED)
    rec.record("")  # empty name
    rec.record("x", ok=False)  # failure with no exception
    rec.record("z", ok="not-a-bool")  # truthy string, not a bool
    rec.record("w", duration="not-a-number")  # wrong-typed duration
    counters = rec.as_dict()["counters"]
    assert counters["steps_run"] == 4


def test_a_recorder_with_no_tolerated_set_still_records() -> None:
    rec = SiteRecorder()
    rec.record("compute_a", ok=False, exc=ValueError("x"))
    assert rec.as_dict()["counters"]["steps_failed"] == 1


def test_failures_are_logged_at_the_declared_level(caplog) -> None:
    """Tolerated -> DEBUG; not tolerated -> WARNING. The same rule the spine applies."""
    import logging

    rec = SiteRecorder(PIPELINE_TOLERATED)
    with caplog.at_level(logging.DEBUG):
        rec.record("compute_cross_asset_signals", ok=False, exc=ValueError("a"))
        rec.record("compute_not_tolerated", ok=False, exc=ValueError("b"))
    # vulture caught a dead `if False else` here (100% confidence) -- the left branch
    # never evaluates, so only `r.levelno` was ever collected. Left over from an edit;
    # simplified to what the set actually holds (ledger R109).
    levels = {r.levelno for r in caplog.records}
    assert logging.DEBUG in levels and logging.WARNING in levels


# ---------------------------------------------------------------------------
# 3. Tolerated comes from the declared set, not the call site
# ---------------------------------------------------------------------------


def test_tolerated_classification_follows_the_declared_set() -> None:
    rec = SiteRecorder(PIPELINE_TOLERATED)
    rec.record("compute_cross_asset_signals", ok=False, exc=ValueError())
    rec.record("compute_definitely_not_a_pipeline_step", ok=False, exc=ValueError())
    by_name = {s["name"]: s for s in rec.as_dict()["steps"]}
    assert by_name["compute_cross_asset_signals"]["tolerated"] is True
    assert by_name["compute_definitely_not_a_pipeline_step"]["tolerated"] is False


def test_a_successful_step_is_never_marked_tolerated() -> None:
    rec = SiteRecorder(PIPELINE_TOLERATED)
    rec.record("compute_cross_asset_signals", ok=True)
    assert rec.as_dict()["steps"][0]["tolerated"] is False


def test_the_declared_set_is_the_pipeline_order() -> None:
    """If this ever diverges, "tolerated" would mean something the pipeline does not do."""
    assert tuple(PIPELINE_TOLERATED) == tuple(MAIN_PIPELINE_ORDER)


# ---------------------------------------------------------------------------
# 4. The real chain renders a real value
# ---------------------------------------------------------------------------


def test_the_full_chain_renders_the_failure(tmp_path) -> None:
    """recorder -> manifest -> build_run_summary -> markdown. The R34 gap, closed."""
    from operator1.report.run_manifest import (
        RunManifest,
        build_run_summary,
        render_run_summary_markdown,
    )

    rec = SiteRecorder(PIPELINE_TOLERATED)
    rec.record("compute_cross_asset_signals", ok=True)
    rec.record("compute_news_sentiment", ok=False, exc=ValueError("no articles"))

    manifest = RunManifest(tmp_path)
    manifest.step_health = rec.as_dict()
    summary = build_run_summary(
        manifest, status="done", events=[], started_at="2026-01-01T00:00:00Z"
    )
    md = render_run_summary_markdown(summary)

    assert "Step health" in md
    assert "compute_news_sentiment" in md, "the failed step must be named, not just counted"
    assert "not recorded" not in md.lower()


def test_an_unfed_manifest_still_says_so() -> None:
    """The old behaviour must remain for a run that genuinely has no records -- silence would
    read as 'no problems'."""
    from operator1.report.run_manifest import RunManifest

    assert "not recorded" in RunManifest(Path(".")).step_health_summary().lower()


# ---------------------------------------------------------------------------
# 5. The call wiring, checked structurally (main() itself needs network/services)
# ---------------------------------------------------------------------------


def _main_tree() -> tuple[ast.Module, ast.FunctionDef]:
    tree = ast.parse(_MAIN_PY.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "main")
    return tree, fn


def test_every_declared_pipeline_step_reports_its_outcome_in_main() -> None:
    """Each of the 17 steps must have BOTH a success and a failure record at its site.

    A step with only a failure record would look permanently broken; only a success record would
    hide every failure. Either is a hole in the health report.
    """
    _tree, fn = _main_tree()
    seen: dict[str, set[bool]] = {}
    for node in ast.walk(fn):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_record_step_site":
            name = (
                node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
            )
            ok = next(
                (
                    k.value.value
                    for k in node.keywords
                    if k.arg == "ok" and isinstance(k.value, ast.Constant)
                ),
                None,
            )
            if isinstance(name, str) and isinstance(ok, bool):
                seen.setdefault(name, set()).add(ok)
    missing_both = [s for s in MAIN_PIPELINE_ORDER if seen.get(s) != {True, False}]
    assert not missing_both, f"steps without both outcomes recorded: {missing_both}"


def test_the_reporter_is_actually_given_the_step_health() -> None:
    """The precise R34 defect: the call existed but never passed the argument."""
    tree = ast.parse(_MAIN_PY.read_text(encoding="utf-8"))
    calls = [
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_report_run_outcome"
    ]
    assert calls, "no _report_run_outcome call found; the reporter was renamed or removed"
    assert any(k.arg == "step_health" for call in calls for k in call.keywords), (
        "every production call must supply step_health, or the section renders 'Not recorded'"
    )


def test_success_records_are_not_buried_in_a_conditional() -> None:
    """A success record nested inside an `if` reports the BRANCH, not the step.

    This is the defect the first insertion pass introduced (a record that inherits the previous
    line's indentation lands inside a neighbouring ``if``), and it is silent: the step looks like
    it never ran whenever its optional branch was not taken. One such record survived into the
    second pass at the ``compute_cross_asset_signals`` site and was found only by this check.

    Detection uses an explicit PARENT MAP and asks whether the record's immediate holder is the
    ``try`` body itself. Two weaker formulations were tried and both were wrong:
      * "is it the last statement of the body" -- a buried record makes the enclosing ``if`` the
        last statement, excluding the very block under suspicion;
      * walking from every ``try`` in the function -- an outer ``try`` also encloses the record,
        so clean sites reported as buried.
    """
    _tree, fn = _main_tree()
    parent: dict[int, ast.AST] = {}
    for node in ast.walk(fn):
        for child in ast.iter_child_nodes(node):
            parent[id(child)] = node

    buried = []
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_record_step_site"):
            continue
        is_success = any(
            k.arg == "ok" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in node.keywords
        )
        if not is_success:
            continue
        expr = parent.get(id(node))  # the `Expr` wrapper around the call
        holder = parent.get(id(expr)) if expr is not None else None
        is_direct = isinstance(holder, ast.Try) and any(x is expr for x in holder.body)
        if not is_direct:
            buried.append((node.lineno, type(holder).__name__))
    assert not buried, (
        "success records must be a direct child of the try body, not nested in a conditional "
        f"(they report a branch instead of the step): {buried}"
    )
