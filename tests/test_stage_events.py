"""Telemetry is the only coupling between the pipeline and the dashboard."""

from __future__ import annotations

import json
import os
from pathlib import Path

from operator1.monitoring import stage_events as se


def _state_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("OP1_RUN_STATE_DIR", str(tmp_path / "run_state"))
    monkeypatch.setenv("OP1_LOG_FILE", str(tmp_path / "pipeline_run.md"))
    return tmp_path / "run_state"


def test_run_start_resets_previous_stage(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)

    se.emit("run_start", run_id="us_sec_edgar:AAPL", pid=os.getpid())
    se.emit("substage_start", stage="7.5.1", index=40, total=46, label="hedge fund")
    current = se.read_current()
    assert current["status"] == "running"
    assert current["stage"] == "7.5.1"
    assert current["index"] == 40

    se.emit("run_done", message="finished")
    assert se.read_current()["status"] == "done"

    # A new run must not inherit the old stage/index/finished_at.
    se.emit("run_start", run_id="us_sec_edgar:MSFT", pid=os.getpid())
    current = se.read_current()
    assert current["status"] == "running"
    assert current["run_id"] == "us_sec_edgar:MSFT"
    assert current.get("index") == 0
    assert current.get("finished_at") is None
    assert current.get("stage") == ""


def test_run_failed_records_error(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)

    se.emit("run_start", pid=os.getpid())
    se.emit("run_failed", message="exit 1")
    current = se.read_current()
    assert current["status"] == "failed"
    assert current["last_error"] == "exit 1"
    assert current["finished_at"]


def test_elapsed_freezes_after_run_ends():
    current = {
        "status": "done",
        "started_at": "2026-01-01T10:00:00+00:00",
        "finished_at": "2026-01-01T10:10:00+00:00",
        "updated_at": "2026-01-01T10:10:00+00:00",
    }
    assert se.elapsed_seconds(current) == 600.0

    running = {
        "status": "running",
        "started_at": "2026-01-01T10:00:00+00:00",
        "finished_at": None,
        "updated_at": "2026-01-01T10:10:00+00:00",
    }
    assert se.elapsed_seconds(running) > 600.0


def test_run_done_clears_stale_substage_error(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)

    se.emit("run_start", pid=os.getpid())
    se.emit("substage_failed", stage="6.9", message="optional model failed")
    assert se.read_current()["last_error"] == "optional model failed"

    se.emit("run_done", message="finished with skips")
    current = se.read_current()
    assert current["status"] == "done"
    assert current.get("last_error") is None


def test_stage_started_at_tracks_current_stage_age(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)

    se.emit("run_start", pid=os.getpid())
    se.emit("substage_start", stage="4.1", index=25, total=46)
    current = se.read_current()
    assert current["stage_started_at"]
    assert se.stage_age_seconds(current) is not None

    se.emit("substage_done", stage="4.1", elapsed=12.5)
    assert se.read_current().get("stage_started_at") is None
    assert se.stage_age_seconds() is None


def test_heartbeat_refreshes_updated_at_without_events(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)

    se.emit("run_start", pid=os.getpid())
    before = se.read_current()["updated_at"]
    events_before = se.read_events()

    se.heartbeat()

    assert se.read_current()["updated_at"] >= before
    assert se.read_events() == events_before


def test_heartbeat_ignores_finished_runs(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)

    se.emit("run_start", pid=os.getpid())
    se.emit("run_done")
    done_at = se.read_current()["updated_at"]

    se.heartbeat()

    assert se.read_current()["updated_at"] == done_at


def test_tail_log_returns_last_lines(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)
    log_path = Path(os.environ["OP1_LOG_FILE"])
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text("".join(f"line {i}\n" for i in range(500)), encoding="utf-8")

    lines = se.tail_log(max_lines=10, max_bytes=4096)

    assert lines[-1] == "line 499"
    assert len(lines) == 10


def test_telemetry_can_be_disabled(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)
    monkeypatch.setenv("OP1_TELEMETRY", "0")

    assert se.enabled() is False
    se.emit("run_start", pid=os.getpid())
    assert se.read_current() == {}


def test_corrupt_current_json_is_safe(tmp_path, monkeypatch):
    state_dir = _state_dir(tmp_path, monkeypatch)
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "current.json").write_text("{not json", encoding="utf-8")

    assert se.read_current() == {}


def test_events_are_jsonl(tmp_path, monkeypatch):
    _state_dir(tmp_path, monkeypatch)
    se.emit("run_start", pid=os.getpid())
    se.emit("step_start", step=1, label="Data")

    raw = (Path(os.environ["OP1_RUN_STATE_DIR"]) / "events.jsonl").read_text()
    records = [json.loads(line) for line in raw.splitlines()]
    assert [r["event"] for r in records] == ["run_start", "step_start"]
