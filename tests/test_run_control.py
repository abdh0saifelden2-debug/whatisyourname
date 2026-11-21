"""Run control must spawn detached and observe only through telemetry."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from operator1.monitoring import run_control as rc
from operator1.monitoring import stage_events as se


def _isolate(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("OP1_RUN_STATE_DIR", str(tmp_path / "run_state"))
    monkeypatch.setenv("OP1_LOG_FILE", str(tmp_path / "pipeline_run.md"))


def test_format_elapsed():
    assert rc.format_elapsed(None) == "--"
    assert rc.format_elapsed(8) == "8s"
    assert rc.format_elapsed(90) == "1m 30s"
    assert rc.format_elapsed(3600 + 4 * 60) == "1h 04m"


def test_progress_fraction_does_not_mix_scales():
    assert rc.progress_fraction({"index": 23, "total": 46}) == 0.5
    assert rc.progress_fraction({"stage": "Step 4", "index": None, "total": None}) == 0.5
    assert rc.progress_fraction({"stage": "starting"}) is None
    assert rc.progress_fraction({"index": 3, "total": 0}) is None


def test_status_is_idle_without_telemetry(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    status = rc.status()
    assert status["state"] == "idle"
    assert status["events"] == []


def test_start_run_spawns_a_real_process_and_refuses_a_second(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)

    cmd = [sys.executable, "-c", "import time; time.sleep(30)"]
    started = rc.start_run(cmd, run_id="test:slow", company="SLOW", market="test")
    try:
        assert started["ok"] is True
        assert se.is_pid_alive(started["pid"])
        assert Path(started["log_path"]).exists()

        status = rc.status()
        assert status["state"] == "running"
        assert status["pid"] == started["pid"]

        second = rc.start_run(cmd, run_id="test:other")
        assert second["ok"] is False
        assert second["reason"] == "already_running"
    finally:
        stopped = rc.stop_run(grace_s=5)
        assert stopped["ok"] is True

    deadline = time.time() + 5
    while time.time() < deadline and se.is_pid_alive(started["pid"]):
        time.sleep(0.1)
    assert not se.is_pid_alive(started["pid"])


def test_stale_state_when_pid_is_gone(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    # A pid that cannot exist on a normal Linux box.
    se.emit("run_start", run_id="test:dead", pid=999_999_999)
    assert rc.status()["state"] == "stale"


def test_stop_without_a_run(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    result = rc.stop_run()
    assert result == {"ok": False, "reason": "not_running"}


def test_dashboard_pid_is_not_used_for_run_state(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    state_dir = Path(os.environ["OP1_RUN_STATE_DIR"])
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "dashboard.pid").write_text(str(os.getpid()))

    assert rc.status()["state"] == "idle"
