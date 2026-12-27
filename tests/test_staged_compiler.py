"""The staged compiler must supervise one continuous loop."""

from __future__ import annotations

import json
from pathlib import Path

import run_backtest_staged as staged


def test_resume_uses_progress_index(tmp_path):
    (tmp_path / "staged_progress.json").write_text(
        json.dumps({"last_completed_idx": 2}), encoding="utf-8"
    )
    assert staged.find_resume_index(str(tmp_path)) == 3


def test_resume_after_completed_checkpoint_advances_one(tmp_path):
    (tmp_path / "state_3.1.pkl").write_bytes(b"checkpoint")
    index = staged.find_resume_index(str(tmp_path))
    expected = next(i + 1 for i, (sid, _) in enumerate(staged.ALL_STAGES) if sid == "3.1")
    assert index == expected


def test_resume_without_anything(tmp_path):
    assert staged.find_resume_index(str(tmp_path)) is None


def test_resume_at_end(tmp_path):
    (tmp_path / "staged_progress.json").write_text(
        json.dumps({"last_completed_idx": len(staged.ALL_STAGES) - 1}),
        encoding="utf-8",
    )
    assert staged.find_resume_index(str(tmp_path)) == len(staged.ALL_STAGES)


def test_frequency_mode_is_not_executed_twice():
    ids = [stage_id for stage_id, _ in staged.ALL_STAGES]
    assert len(ids) == len(set(ids))
    if staged._frequency_mode() == "sequential":
        assert any(stage_id.startswith("2.S.") for stage_id in ids)
        assert "2.W1" not in ids
    else:
        assert not any(stage_id.startswith("2.S.") for stage_id in ids)
        assert "2.W1" in ids and "2.W2" in ids
        assert len(ids) == 58  # 11 stage-1 + 2 + 4 freq + 40 stages 3-7 + profile


def test_supervisor_does_not_restart_per_stage():
    source = Path(staged.__file__).read_text(encoding="utf-8")
    assert "os.execv" not in source
    assert "Spawning detached process for sub-stage" not in source
    # One loop over the remaining stages.
    assert "for i in range(start_idx, total):" in source
    # Absolute path to the child, not a cwd-relative guess.
    assert 'Path(__file__).resolve().with_name("backtest_runner.py")' in source


def test_runner_timeouts_are_advisory():
    runner = Path(staged.__file__).with_name("operator1").joinpath("stages", "runner.py")
    source = runner.read_text(encoding="utf-8")
    assert "from concurrent.futures import" not in source
    assert "future.result(timeout=" not in source
    assert "_start_budget_watchdog" in source


# ---------------------------------------------------------------------------
# R195: _load_progress swallowed a corrupt file silently


def test_load_progress_reports_a_corrupt_file(tmp_path, capsys):
    """A corrupt progress file resets every prior stage's results, so the
    reader must say so instead of discarding the error."""
    (tmp_path / staged._PROGRESS_FILENAME).write_text("{not json", encoding="utf-8")
    assert staged._load_progress(str(tmp_path)) == {}
    out = capsys.readouterr().out
    assert "Could not read" in out
    assert staged._PROGRESS_FILENAME in out


def test_load_progress_returns_saved_progress(tmp_path, capsys):
    (tmp_path / staged._PROGRESS_FILENAME).write_text(
        json.dumps({"stages": [{"stage": 1}]}), encoding="utf-8"
    )
    assert staged._load_progress(str(tmp_path)) == {"stages": [{"stage": 1}]}
    assert capsys.readouterr().out == ""


def test_load_progress_absent_file_is_silent(tmp_path, capsys):
    assert staged._load_progress(str(tmp_path)) == {}
    assert capsys.readouterr().out == ""
