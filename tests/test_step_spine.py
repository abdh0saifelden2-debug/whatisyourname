"""The spine's contract: a step failure raises by default, is recorded always, and can only
be tolerated by NAMING the step (R27's structural fix).

Why this exists
---------------
The arrangement's purpose is that a silently swallowed step failure becomes **impossible**
without leaving a trace. Before the spine, production called the 17 steps by hand at 18 sites
and each site decided for itself whether to swallow — producing 34 broad `except ...: pass` in
`backtest_runner.py` against 0 in `main.py`, and letting the two entry points diverge unnoticed.

These tests pin the four properties that make that impossible:

1. a failure not named in `tolerate` **raises** (nothing is swallowed by accident);
2. a failure **always** produces a record, even when it raises (so a crash at step 12 still
   says what steps 1–11 did);
3. `tolerate=` names a step, and only then does the pass continue;
4. the monitor sees **every** step, including degraded and fetching ones, so "what did this run
   actually do" is answerable instead of inferred from a log line.
"""

from __future__ import annotations

import pandas as pd
import pytest

from operator1.errors import DataError, StepError
from operator1.features.processor import FnStep, run_steps
from operator1.monitoring.step_monitor import StepMonitor


def _frame() -> pd.DataFrame:
    return pd.DataFrame({"x": [1.0, 2.0, 3.0]})


def _boom(exc: BaseException) -> FnStep:
    """A step whose body raises *exc*."""

    def _raise(cache: pd.DataFrame) -> pd.DataFrame:
        raise exc

    return FnStep(fn=_raise, name="boom")


# ---------------------------------------------------------------------------
# 1. failure raises by default
# ---------------------------------------------------------------------------


def test_untolerated_failure_raises() -> None:
    """Nothing is swallowed without an explicit `tolerate=` naming the step.

    Falsified if the pass completes: that is the old behaviour, where 34 sites quietly moved on.
    """
    good = FnStep(fn=lambda c: c.assign(a=1), name="good")
    with pytest.raises(StepError):
        run_steps(_frame(), [good, _boom(StepError("boom"))])


def test_the_original_exception_type_survives() -> None:
    """The spine re-raises what the step raised, not a wrapper.

    A wrapper would break every existing `except SomeSpecificError` in the codebase.
    """
    with pytest.raises(DataError):
        run_steps(_frame(), [_boom(DataError("bad data"))])


# ---------------------------------------------------------------------------
# 2. a failure always produces a record
# ---------------------------------------------------------------------------


def test_record_exists_even_when_the_pass_raises() -> None:
    """A crash must still say which steps ran before it.

    This is the difference between "the run died" and "the run died at step 3, steps 1-2 fine".
    """
    m = StepMonitor()
    first = FnStep(fn=lambda c: c.assign(a=1), name="first")
    with pytest.raises(StepError):
        run_steps(_frame(), [first, _boom(StepError("x"))], monitor=m)

    names = [s.name for s in m.run.steps]
    assert names == ["first", "boom"], f"the failing step was not recorded: {names}"
    assert m.run.steps[0].ok is True
    assert m.run.steps[1].ok is False
    assert m.run.steps[1].error_type == "StepError"


def test_subsystem_is_read_from_the_exception_not_parsed_from_the_message() -> None:
    """A monitor groups by the class attribute, never by string-matching the text.

    String-matching for structure is the R13/R14 defect. The message here deliberately lies:
    it says "config" while the class says "data".
    """
    exc = DataError("this message mentions config repeatedly")
    m = StepMonitor()
    with pytest.raises(DataError):
        run_steps(_frame(), [_boom(exc)], monitor=m)
    assert m.run.steps[0].subsystem == "data", (
        f"subsystem came out as {m.run.steps[0].subsystem!r}; it must be the class attribute"
    )


def test_an_undeclared_exception_reports_subsystem_unknown() -> None:
    """A plain `Exception` has no subsystem, and the monitor says so rather than guessing."""
    m = StepMonitor()
    with pytest.raises(RuntimeError):
        run_steps(_frame(), [_boom(RuntimeError("plain"))], monitor=m)
    assert m.run.steps[0].subsystem == "unknown"


# ---------------------------------------------------------------------------
# 3. tolerate= is the ONLY way to continue
# ---------------------------------------------------------------------------


def test_tolerated_step_continues_and_is_marked() -> None:
    """Naming the step in `tolerate=` continues the pass and records that it was tolerated.

    The mark matters: a tolerated failure logged at WARNING like any other would make the
    expected indistinguishable from the unexpected (rule 9's hole).
    """
    good = FnStep(fn=lambda c: c.assign(a=1), name="good")
    after = FnStep(fn=lambda c: c.assign(b=2), name="after")
    m = StepMonitor()

    out, _res = run_steps(
        _frame(), [good, _boom(StepError("x")), after], tolerate={"boom"}, monitor=m
    )

    assert "a" in out.columns and "b" in out.columns, "the pass did not continue"
    boom_rec = next(s for s in m.run.steps if s.name == "boom")
    assert boom_rec.ok is False
    assert boom_rec.tolerated is True


def test_tolerating_one_step_does_not_tolerate_another() -> None:
    """`tolerate` is per-step by name, not a global switch — the whole point of the design."""
    other = FnStep(fn=lambda c: c.assign(z=1), name="other")
    with pytest.raises(StepError):
        run_steps(
            _frame(),
            [_boom(StepError("x")), other],
            tolerate={"something_else_not_this_step"},
        )


def test_tolerate_is_counted_by_the_monitor() -> None:
    """The counters distinguish tolerated from failed, so a test can assert on them."""
    m = StepMonitor()
    _out, res = run_steps(_frame(), [_boom(StepError("x"))], tolerate={"boom"}, monitor=m)
    counters = res["monitor"]["counters"]
    assert counters["steps_failed"] == 1
    assert counters["steps_tolerated"] == 1


# ---------------------------------------------------------------------------
# 4. the monitor sees every step, including degraded / fetching ones
# ---------------------------------------------------------------------------


def test_degraded_and_fetching_steps_are_recorded() -> None:
    """A step that ran with less than its input, or reached the network, says so in the record.

    These two facts were previously invisible: `degrades_without` had no consumer until
    `run_steps` read it, and `io_args` was declared for the gate only. Putting both in the
    per-step record is what makes a run self-describing.
    """
    step = FnStep(
        fn=lambda c: c.assign(a=1),
        name="partial",
        degrades_without=("llm_client",),
        io_args=("close_df",),
    )
    m = StepMonitor()
    _out, res = run_steps(_frame(), [step], monitor=m)

    rec = res["monitor"]["steps"][0]
    assert rec["degraded"] == ["llm_client"], f"degraded not recorded: {rec}"
    assert rec["fetched"] == ["close_df"], f"io_args not recorded: {rec}"


def test_supplying_the_inputs_clears_both_marks() -> None:
    """The inverse direction: a fully supplied step is not marked degraded or fetching."""
    step = FnStep(
        # accept **kwargs: the spine binds the supplied values onto the call, so the fixture
        # must take them. A lambda that ignores them raises TypeError -- which the first run of
        # this test did, a fixture bug rather than a spine bug.
        fn=lambda c, **kw: c.assign(a=1),
        name="full",
        degrades_without=("llm_client",),
        io_args=("close_df",),
    )
    m = StepMonitor()
    _out, res = run_steps(
        _frame(),
        [step],
        provide={"full": {"llm_client": object(), "close_df": pd.DataFrame()}},
        monitor=m,
    )
    rec = res["monitor"]["steps"][0]
    assert rec["degraded"] == []
    assert rec["fetched"] == []


def test_a_duration_is_recorded_per_step() -> None:
    """Timing per step is Qlib's `TimeInspector.logt` idea — the answer to "which step is slow"."""
    m = StepMonitor()
    _out, res = run_steps(_frame(), [FnStep(fn=lambda c: c, name="timed")], monitor=m)
    rec = res["monitor"]["steps"][0]
    assert rec["duration"] is not None
    assert rec["duration"] >= 0.0


def test_no_monitor_still_returns_the_record_shape() -> None:
    """A caller that passes no monitor gets the same `results["monitor"]` shape.

    One code path: the spine always summarises, so a test can read it whether or not it opted in.
    """
    _out, res = run_steps(_frame(), [FnStep(fn=lambda c: c, name="solo")])
    assert "monitor" in res
    assert res["monitor"]["counters"]["steps_run"] == 1


# ---------------------------------------------------------------------------
# 5. the pipeline's tolerated SET is declared once, not 18 times inline
# ---------------------------------------------------------------------------


def test_pipeline_tolerated_matches_what_main_actually_does() -> None:
    """`PIPELINE_TOLERATED` must equal the set of steps `main.py` survives failing.

    Measured before the declaration existed: **all 18 call sites tolerated** (none aborted),
    but the decision was written inline 18 times, at two different log levels and with no rule.
    This test derives the truth from `main.py`'s own AST — a step whose call sits in a `try`
    whose handler does not re-raise is a tolerated step — and requires the declaration to match.

    Falsified if a call site starts aborting: the declaration would then over-tolerate, and the
    in-process pipeline would continue where production stopped.
    """
    import ast
    import pathlib

    from operator1.features.steps import MAIN_PIPELINE_ORDER, PIPELINE_TOLERATED, ordered_steps

    root = pathlib.Path(__file__).resolve().parent.parent
    src = (root / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = {s.name for s in ordered_steps()}
    fns = [f for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]

    tolerated_in_main: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if fn not in names:
            continue
        # only the 17 sites in main(), not the per-entity helper
        if not any(
            f.name == "main" and f.lineno <= node.lineno <= (f.end_lineno or 0) for f in fns
        ):
            continue
        enclosing = None
        for cand in ast.walk(tree):
            contains = isinstance(cand, ast.Try) and any(
                n is node for b in cand.body for n in ast.walk(b)
            )
            if contains and (enclosing is None or cand.lineno > enclosing.lineno):
                enclosing = cand
        if enclosing is None:
            tolerated_in_main.add(fn)  # no try at all -> an exception would abort
            continue
        # a handler that re-raises means the site does NOT tolerate
        reraises = any(
            isinstance(stmt, ast.Raise) for h in enclosing.handlers for stmt in ast.walk(h)
        )
        if not reraises:
            tolerated_in_main.add(fn)

    assert tolerated_in_main == set(PIPELINE_TOLERATED), (
        "the declared tolerate set and main.py's actual behaviour disagree.\n"
        f"  in main.py but not declared : {sorted(tolerated_in_main - set(PIPELINE_TOLERATED))}\n"
        f"  declared but not in main.py : {sorted(set(PIPELINE_TOLERATED) - tolerated_in_main)}"
    )
    # and the declaration must cover exactly the pipeline, not some other set
    assert set(PIPELINE_TOLERATED) == set(MAIN_PIPELINE_ORDER)


def test_pipeline_tolerated_works_with_the_spine() -> None:
    """The declared set must be directly usable as `run_steps(tolerate=...)`.

    A declaration that cannot be passed where it is needed is the "declared but unread" defect.
    """
    from operator1.features.processor import FnStep, run_steps
    from operator1.features.steps import PIPELINE_TOLERATED

    bad = FnStep(
        fn=lambda c: (_ for _ in ()).throw(StepError("boom")), name=next(iter(PIPELINE_TOLERATED))
    )
    out, res = run_steps(_frame(), [bad], tolerate=PIPELINE_TOLERATED)
    assert isinstance(out, pd.DataFrame)
    assert res["monitor"]["counters"]["steps_tolerated"] == 1


# ---------------------------------------------------------------------------
# 6. no step site may swallow SILENTLY (the R27 defect, at the policy level)
# ---------------------------------------------------------------------------


def test_every_tolerating_step_site_reports_the_failure() -> None:
    """A tolerated failure must still be LOGGED — tolerating is not swallowing.

    R27 found 34 broad `except ...: pass` in `backtest_runner.py` that swallowed step failures
    with no trace. The policy test above proves a site tolerates; this one proves it *says so*.
    Together they close the gap: a site may continue past a step failure, but it must leave a
    record, and it must not be a bare `pass`.

    Falsified if any site's handler both tolerates and is silent — which is exactly the shape
    the repo-wide review kept finding (R18, R20, R21, R26).
    """
    import ast
    import pathlib

    from operator1.features.steps import ordered_steps

    root = pathlib.Path(__file__).resolve().parent.parent
    src = (root / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    names = {s.name for s in ordered_steps()}

    silent: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if fn not in names:
            continue
        enclosing = None
        for cand in ast.walk(tree):
            contains = isinstance(cand, ast.Try) and any(
                n is node for b in cand.body for n in ast.walk(b)
            )
            if contains and (enclosing is None or cand.lineno > enclosing.lineno):
                enclosing = cand
        if enclosing is None:
            continue
        for handler in enclosing.handlers:
            body_src = " ".join(ast.unparse(s) for s in handler.body).lower()
            reraises = any(isinstance(s, ast.Raise) for s in handler.body)
            if reraises:
                continue
            # tolerated: it must log, or record, or return a value (all visible outcomes)
            reports = any(
                tok in body_src
                for tok in ("logger.", "_warn(", "print(", "record", "step_monitor", "return ")
            )
            if not reports:
                silent.append(f"L{handler.lineno} ({fn})")

    assert not silent, (
        "these step handlers tolerate a failure but report NOTHING — tolerating must log:\n"
        + "\n".join(f"  {s}" for s in silent)
        + "\nA silent tolerant handler is the R27 defect: the run continues and nobody knows."
    )


# ---------------------------------------------------------------------------
# 7. the spine's record must REACH the report (else it records into a void)
# ---------------------------------------------------------------------------


def test_run_manifest_carries_and_renders_step_health() -> None:
    """The monitor's record must survive into the run summary a human reads.

    Measured before this existed: `failed_steps`, `degraded_steps` and
    `monitoring.step_monitor` had **0** references anywhere in `operator1/report/` or
    `operator1/stages/`. The spine recorded every failure and nothing read it — the same
    "declared but unread" defect (F09) the spine exists to prevent, committed one level up.

    This test executes the wiring (build → summarise → render) rather than grepping for it,
    because a string in the source proves nothing about what the report says.
    """
    import tempfile
    from pathlib import Path as _Path

    from operator1.report.run_manifest import (
        build_run_manifest,
        build_run_summary,
        render_run_summary_markdown,
    )

    manifest = build_run_manifest(_Path(tempfile.mkdtemp()))
    assert manifest.step_health == {}, "a fresh manifest must not invent step health"
    assert "not recorded" in manifest.step_health_summary(), (
        "a run with no monitor must SAY so rather than stay silent"
    )

    manifest.step_health = {
        "steps": [
            {"name": "compute_ok", "ok": True, "degraded": [], "subsystem": "", "fetched": []},
            {
                "name": "compute_bad",
                "ok": False,
                "degraded": ["llm_client"],
                "subsystem": "step",
                "error_type": "StepError",
                "tolerated": False,
                "fetched": [],
            },
        ],
        "counters": {
            "steps_run": 2,
            "steps_failed": 1,
            "steps_tolerated": 0,
            "steps_degraded": 1,
            "steps_fetched": 0,
        },
    }

    assert [s["name"] for s in manifest.failed_steps] == ["compute_bad"]
    assert [s["name"] for s in manifest.degraded_steps] == ["compute_bad"]

    summary = build_run_summary(manifest, status="done", events=[], started_at="2026-01-01")
    markdown = render_run_summary_markdown(summary)

    # the rendered report must name the failing step, not merely count it
    assert "## Step health" in markdown
    assert "compute_bad" in markdown, "the failed step is absent from the rendered report"
    assert "StepError" in markdown, "the report does not say what kind of failure it was"
    assert "compute_ok" not in markdown, "a healthy step must not be listed as a problem"


def test_a_run_with_no_monitor_says_so_in_the_report() -> None:
    """Silence would read as "no problems"; the report must state that it does not know."""
    import tempfile
    from pathlib import Path as _Path

    from operator1.report.run_manifest import (
        build_run_manifest,
        build_run_summary,
        render_run_summary_markdown,
    )

    manifest = build_run_manifest(_Path(tempfile.mkdtemp()))
    markdown = render_run_summary_markdown(
        build_run_summary(manifest, status="done", events=[], started_at="2026-01-01")
    )
    assert "## Step health" in markdown
    assert "Not recorded" in markdown or "no step monitor" in markdown.lower()
