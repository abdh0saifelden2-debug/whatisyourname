"""The CI monitor script: its contract, and the two bugs that made it lie.

Why this file exists
--------------------
CI was previously "monitored" by starting a *local* full-suite run, polling it a few times, and
cancelling it at 37 minutes with **no result at all** — which both contradicted the standing rule
("the full suite runs on CI, never locally") and produced no evidence. `scripts/ci_monitor.sh`
replaces that. These tests pin the properties that matter, each of which corresponds to something
that was actually wrong at some point:

1. **The failure path must be reachable and honest.** A first version printed
   ``RESULT: failure (exit 0)`` because it read ``$?`` after ``fi`` — the exit status of the ``if``
   statement, not of ``gh``. A monitor that reports a contradictory status is worse than no
   monitor.
2. **``--diagnose`` must target the latest FAILED run.** An earlier version resolved the latest run
   overall and cheerfully "diagnosed" a success, printing nothing useful.
3. **Every documented exit code must exist in the script.** Callers branch on them.
4. **The workflow it reads must still have the structure the script assumes** (one ``tests`` job,
   a fast and a slow pass). If that changes, the monitor's failure-diagnosis advice goes stale.

What is deliberately NOT tested here
------------------------------------
No network. The script's live behaviour is verified by running it (``--list``, a known-failed run,
a known-success run), which needs ``gh`` auth and is therefore not a unit test. What *is* testable
offline is the script's logic contract and the workflow assumptions, and that is what follows.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess

import pytest
import yaml

_REPO = pathlib.Path(__file__).resolve().parents[1]
_SCRIPT = _REPO / "scripts" / "ci_monitor.sh"
_WORKFLOW = _REPO / ".github" / "workflows" / "tests.yml"


def _src() -> str:
    return _SCRIPT.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. It is a valid, runnable script
# ---------------------------------------------------------------------------


def test_the_script_exists_and_is_executable() -> None:
    assert _SCRIPT.is_file(), "the CI monitor script is missing"
    assert _SCRIPT.stat().st_mode & 0o111, "scripts/ci_monitor.sh is not executable"


def test_the_script_parses_as_bash() -> None:
    """`bash -n` catches the quoting failures this script is prone to.

    Skips ONLY when bash is genuinely absent from the image (the permitted environment limit,
    rule 9). CI runs ubuntu-latest, which always ships bash, so in the environment that matters
    this executes rather than skipping.
    """
    bash = shutil.which("bash")
    if bash is None:  # pragma: no cover - ubuntu-latest always has bash
        pytest.skip("bash not present on this image (the script itself requires it)")
    proc = subprocess.run([bash, "-n", str(_SCRIPT)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"bash syntax error: {proc.stderr}"


# ---------------------------------------------------------------------------
# 2. The exit-code contract, including the bug that produced "failure (exit 0)"
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("code", [0, 1, 8, 9, 10])
def test_every_documented_exit_code_is_used(code: int) -> None:
    """The header documents 0/1/8/9/10; each must appear as an actual `exit`."""
    src = _src()
    assert re.search(rf"exit {code}\b", src), f"exit code {code} is documented but never used"


def test_the_watch_status_is_captured_from_gh_itself() -> None:
    """The exact bug: `rc=$?` after `fi` reads the IF's status, not gh's.

    Asserted structurally because the wrong form looks entirely reasonable in review — that is why
    it shipped and produced `RESULT: failure (exit 0)`.
    """
    src = _src()
    assert "gh run watch" in src
    # gh must be invoked OUTSIDE an `if` condition so `$?` is its own status.
    assert not re.search(r"if\s+timeout\s+\d+\s+gh run watch", src), (
        "gh run watch is the condition of an `if`; `$?` after `fi` would be the if-statement's "
        "status (always 0), which is what produced 'RESULT: failure (exit 0)'"
    )
    # and the status must be captured immediately after the invocation
    assert re.search(r"gh run watch[^\n]*\n\s*rc=\$\?", src), (
        "the exit status is not captured on the line after `gh run watch`"
    )


def test_a_failure_prints_the_diagnosis() -> None:
    """A failing run must show WHY, not just that it failed."""
    src = _src()
    assert "diagnose " in src, "the failure path never calls diagnose()"
    assert "--log-failed" in src


# ---------------------------------------------------------------------------
# 3. --diagnose targets a FAILED run
# ---------------------------------------------------------------------------


def test_diagnose_uses_the_failed_run_resolver() -> None:
    """An earlier version resolved the latest run overall, so it diagnosed a success."""
    src = _src()
    block = src[src.index("--diagnose)") : src.index("--diagnose)") + 500]
    assert "latest_failed_run" in block, (
        "--diagnose must resolve a FAILED run; resolving the latest run diagnoses a success"
    )
    assert "latest_failed_run()" in src, "the resolver is referenced but not defined"


def test_the_failed_run_resolver_queries_failures() -> None:
    src = _src()
    block = src[src.index("latest_failed_run()") : src.index("latest_failed_run()") + 600]
    assert "--status failure" in block


# ---------------------------------------------------------------------------
# 4. The workflow assumptions still hold
# ---------------------------------------------------------------------------


def test_the_workflow_is_valid_yaml() -> None:

    data = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and "jobs" in data


def test_the_workflow_still_has_a_tests_job_with_two_passes() -> None:
    """The monitor's failure advice assumes a fast and a slow pass exist."""

    data = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert "tests" in data["jobs"], f"jobs changed: {list(data['jobs'])}"
    steps = data["jobs"]["tests"].get("steps", [])
    names = " ".join(s.get("name", "") for s in steps).lower()
    assert "fast pass" in names, "the fast pass step is gone; the monitor's advice is stale"
    assert "slow pass" in names, "the slow pass step is gone; the monitor's advice is stale"


def test_every_test_step_actually_has_a_run_command() -> None:
    """A step with a `name` but no `run`/`uses` is a no-op that reads as coverage.

    This is the shape that made an earlier inspection of this file look broken: the display
    dropped a `run: |` line and the slow pass appeared to have no command. It does — and this
    assertion is what distinguishes a display artefact from a real defect.
    """

    data = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    for job_name, job in data["jobs"].items():
        for step in job.get("steps", []):
            label = step.get("name", "(unnamed)")
            assert "run" in step or "uses" in step, (
                f"{job_name}/{label} has neither `run` nor `uses`, so it does nothing"
            )


def test_the_workflow_uploads_results_even_on_failure() -> None:
    """The junit artifact is how a failure gets diagnosed without a rerun."""

    data = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    uploads = [
        s
        for s in data["jobs"]["tests"].get("steps", [])
        if "upload-artifact" in str(s.get("uses", ""))
    ]
    assert uploads, "no artifact upload step"
    assert any("always()" in str(s.get("if", "")) for s in uploads), (
        "the artifact upload is not `if: always()`, so a failing run loses its junit report -- "
        "exactly when it is needed"
    )


# ---------------------------------------------------------------------------
# 5. The donor-derived PR path
# ---------------------------------------------------------------------------


def test_the_pr_path_uses_ghs_own_watch() -> None:
    """Adopted from gh-dash (read at source): delegate the wait to gh, never hand-roll polling.

    gh-dash's watchChecks.go runs gh pr checks --watch --fail-fast, in a background goroutine, and
    then reads the SUCCESS/FAILURE rollup. The lesson -- do not poll by hand -- is the same one
    this script's run-scoped `gh run watch` form follows.
    """
    src = _src()
    assert "gh pr checks" in src, "the donor's PR-scoped path was dropped"
    assert "--watch" in src and "--fail-fast" in src, (
        "the PR path must use gh's own blocking watch with fail-fast, per the donor"
    )


def test_a_missing_pr_is_reported_rather_than_crashing() -> None:
    """gh pr checks on a branch with no PR gives a less clear error than saying so."""
    src = _src()
    assert "no open PR for branch" in src
    block = src[src.index("--pr)") : src.index("--pr)") + 900]
    assert "exit 8" in block, "a missing PR must exit with the documented 'nothing to watch' code"


def test_the_donor_is_credited_in_the_script() -> None:
    """Rule 7: a ported structure cites the donor file and function."""
    src = _src()
    assert "gh-dash" in src
    assert "watchChecks.go" in src


# ---------------------------------------------------------------------------
# The skill reviewer's INTENTIONAL marker (rule 11's tool)
# ---------------------------------------------------------------------------


def test_an_intentional_marker_silences_a_handler_but_a_bare_pass_does_not(tmp_path) -> None:
    """The marker must be an ANSWER, not a blanket suppression.

    Two files differing only by a `# INTENTIONAL` comment: the bare one must be reported, the
    marked one must not. Without this pair, a bug in the marker logic could silence every finding
    and the reviewer would look clean while seeing nothing.
    """
    import subprocess
    import sys

    repo = pathlib.Path(__file__).resolve().parents[1]
    bare = tmp_path / "bare.py"
    bare.write_text(
        "def f():\n    try:\n        g()\n    except ValueError:\n        pass\n", encoding="utf-8"
    )
    marked = tmp_path / "marked.py"
    marked.write_text(
        "def f():\n    try:\n        g()\n    except ValueError:\n"
        "        # INTENTIONAL: the fall-through is the control flow\n        pass\n",
        encoding="utf-8",
    )
    script = repo / "scripts" / "skill_review.py"
    out_bare = subprocess.run(
        [sys.executable, str(script), str(bare)], capture_output=True, text=True, check=False
    )
    out_marked = subprocess.run(
        [sys.executable, str(script), str(marked)], capture_output=True, text=True, check=False
    )
    assert out_bare.returncode == 1, f"the bare handler was not reported: {out_bare.stdout}"
    assert "silent-handler" in out_bare.stdout
    assert out_marked.returncode == 0, f"the marked handler was still reported: {out_marked.stdout}"
