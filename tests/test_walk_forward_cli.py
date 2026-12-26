"""The `--walk-forward` path must be reachable, safe by default, and guarded.

``operator1/models/segment_plan.py`` existed with **zero consumers** -- the same
"declared but unread" defect the plans keep finding (``Segments.valid``, the
un-consumed ``n_real_obs``). These tests are what make it reachable *and* keep it
honest:

* **Off by default**: without ``--walk-forward`` the CLI behaves exactly as
  before, so nothing about existing runs changes.
* **Dry run by default**: planning never executes the pipeline, because a sweep
  costs N full runs. ``--run-plan`` is the only way to execute.
* **Guarded**: ``--run-plan`` refuses a sub-stage ``--stage``, since a
  window x sub-stage matrix multiplies the work for no benefit.
* **Leak-free**: every printed and written window satisfies
  ``train_end < test_start``.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_RUNNER = _REPO_ROOT / "backtest_runner.py"


def _run(*args: str, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_RUNNER), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=_REPO_ROOT,
    )


def _plan(tmp_path: pathlib.Path, *args: str) -> dict:
    result = _run(
        "--market",
        "us_sec_edgar",
        "--company",
        "AAPL",
        "--end-date",
        "2024-12-31",
        *args,
        "--run-dir",
        str(tmp_path),
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads((tmp_path / "walk_forward_plan.json").read_text())


@pytest.fixture(scope="module")
def cli_available() -> None:
    """The CLI must at least import; a broken import would fail every test here."""
    result = _run("--help", timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


def test_flags_are_documented(cli_available: None) -> None:
    out = _run("--help").stdout
    for flag in ("--walk-forward", "--wf-step", "--wf-type", "--wf-valid", "--run-plan"):
        assert flag in out, f"{flag} is not documented in --help"


def test_expanding_plan_is_leak_free_and_anchored(cli_available, tmp_path) -> None:
    plan = _plan(tmp_path, "--walk-forward", "4")

    assert plan["plan_type"] == "expanding"
    assert len(plan["windows"]) == 4
    for window in plan["windows"]:
        assert window["train_end"] < window["test_start"], window
        assert window["test_days"] == 21

    # The LAST window ends exactly at --end-date: a sweep reproduces the run the
    # user already knows rather than silently shifting what the end date means.
    assert plan["windows"][-1]["test_end"] == "2024-12-31"

    # Expanding: the training window grows.
    counts = [w["train_days"] for w in plan["windows"]]
    assert counts == sorted(counts) and counts[-1] > counts[0]


def test_sliding_plan_holds_its_train_length(cli_available, tmp_path) -> None:
    plan = _plan(tmp_path, "--walk-forward", "3", "--wf-type", "sliding")

    assert plan["plan_type"] == "sliding"
    lengths = {w["train_days"] for w in plan["windows"]}
    assert len(lengths) == 1, f"sliding train length drifted: {lengths}"
    assert plan["windows"][-1]["test_end"] == "2024-12-31"
    for window in plan["windows"]:
        assert window["train_end"] < window["test_start"]


def test_dry_run_does_not_execute_the_pipeline(cli_available, tmp_path) -> None:
    """Without --run-plan the command only plans; nothing is run."""
    result = _run(
        "--walk-forward",
        "2",
        "--run-dir",
        str(tmp_path),
    )
    assert result.returncode == 0
    assert "Dry run" in result.stdout
    # No per-window run directories were created.
    assert not [p for p in tmp_path.iterdir() if p.is_dir() and p.name.startswith("wf_")]


def test_run_plan_refuses_a_sub_stage(cli_available, tmp_path) -> None:
    """A window x sub-stage matrix is almost never what a user means."""
    result = _run(
        "--walk-forward",
        "2",
        "--run-plan",
        "--stage",
        "7.5",
        "--run-dir",
        str(tmp_path),
    )
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert "top-level --stage" in combined, combined[-1500:]


def test_wf_valid_block_precedes_the_test_window(cli_available, tmp_path) -> None:
    plan = _plan(tmp_path, "--walk-forward", "3", "--wf-valid", "10")
    for window in plan["windows"]:
        assert window["valid"] is not None
        assert window["valid"][1] < window["test_start"]


def test_plan_is_written_as_real_json(cli_available, tmp_path) -> None:
    """A strict parser must accept it -- the NaN-dialect defect, in this file."""
    _plan(tmp_path, "--walk-forward", "2")
    text = (tmp_path / "walk_forward_plan.json").read_text()
    assert "NaN" not in text
    assert "Infinity" not in text


def test_too_many_windows_fails_loudly(cli_available, tmp_path) -> None:
    """Asking for more windows than history allows must not silently under-deliver.

    `SegmentPlan._anchors` stops when the index runs out, so without this guard a
    request for 999 windows would SUCCEED with fewer -- and a caller comparing two
    sweeps would be comparing different window counts without being told. Caught
    by this test: the first version of the handler did exactly that.
    """
    result = _run(
        "--walk-forward",
        "999",
        "--run-dir",
        str(tmp_path),
    )
    assert result.returncode != 0, "999 windows succeeded, so the guard is missing"
    combined = result.stdout + result.stderr
    # Assert on content that cannot drift with wording: the requested count and
    # the fact that a shortfall was reported. An earlier version of this test
    # asserted the literal word "history", which broke when the message changed
    # to "trading days" -- the assertion was over-specified, not the code wrong.
    assert "999" in combined, combined[-800:]
    combined_lower = combined.lower()
    assert any(word in combined_lower for word in ("fit in", "only", "reduce")), combined[-800:]
