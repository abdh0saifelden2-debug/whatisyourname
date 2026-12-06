"""The dashboard must be a viewer, never the owner of the pipeline.

These are source-level checks on purpose: importing the dashboard pulls in
NiceGUI and starts a UI runtime, which is irrelevant to the contract being
tested.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _dashboard_tree() -> ast.Module:
    return ast.parse((REPO / "dashboard.py").read_text(encoding="utf-8"))


def _function_source(name: str) -> str:
    source = (REPO / "dashboard.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            segment = ast.get_source_segment(source, node)
            assert segment is not None
            return segment
    raise AssertionError(f"{name} not found in dashboard.py")


def test_run_button_uses_the_detached_launcher():
    body = _function_source("run_pipeline")
    assert "rc.start_run(" in body
    # No pipe to drain: a browser refresh must not be able to block the run.
    assert "create_subprocess_exec" not in body
    assert "proc.stdout" not in body
    assert "await" not in body


def test_dashboard_has_no_in_memory_run_state():
    source = (REPO / "dashboard.py").read_text(encoding="utf-8")
    assert "analysis_running" not in source
    assert "analysis_log" not in source


def test_dashboard_monitor_reads_telemetry_only():
    source = (REPO / "dashboard.py").read_text(encoding="utf-8")
    assert "def render_run_monitor(" in source
    assert "rc.status()" in source
    assert "rc.progress_fraction(" in source
    assert "class _LogFollower" in source


def test_dashboard_bind_address_is_configurable():
    source = (REPO / "dashboard.py").read_text(encoding="utf-8")
    assert "OP1_HOST" in source
    assert "OP1_PORT" in source
    assert "dashboard.pid" in source


def test_systemd_unit_does_not_kill_the_pipeline():
    unit = (REPO / "scripts" / "op1-dashboard.service").read_text(encoding="utf-8")
    assert "KillMode=process" in unit
    assert "Restart=always" in unit


def test_start_script_detaches_with_setsid():
    script = (REPO / "scripts" / "start-dashboard.sh").read_text(encoding="utf-8")
    assert "setsid nohup" in script
    assert "dashboard.pid" in script


def test_start_script_reports_why_a_start_failed():
    script = (REPO / "scripts" / "start-dashboard.sh").read_text(encoding="utf-8")
    # A missing pid must not be the only diagnostic: show the log tail and
    # distinguish "port busy" from "process died while starting".
    assert "port_in_use" in script
    assert "tail_log" in script
    assert "Dashboard exited during startup" in script
    # A start that fails must remove the pid file it may have inherited.
    assert 'rm -f "$PID_FILE"' in script


def test_start_script_can_recover_a_lost_pid_file():
    script = (REPO / "scripts" / "start-dashboard.sh").read_text(encoding="utf-8")
    assert "listener_pid" in script
    assert "Recovered dashboard pid" in script


def test_dashboard_pid_is_written_only_after_startup():
    source = (REPO / "dashboard.py").read_text(encoding="utf-8")
    assert "app.on_startup(_record_dashboard_pid)" in source
    # The pid file is written from the startup hook, not in the module body:
    # a process that fails to bind must not leave a pid file behind.
    hook = _function_source("_record_dashboard_pid")
    assert "dashboard.pid" in hook
    assert "os.getpid()" in hook


def test_long_background_tasks_notify_safely():
    source = (REPO / "dashboard.py").read_text(encoding="utf-8")
    assert "def _safe_notify(" in source
    health = _function_source("_run_health_check")
    assert "ui.notify(" not in health.replace("_safe_notify(", "")


# ---------------------------------------------------------------------------
# Kaggle results must be visible in the Report tab.
#
# The kernel writes its outputs to /kaggle/working/cache, which is pulled back
# to cache/kaggle/<owner>_<kernel>/. The Report tab reads cache/. Without a
# fallback, a completed Kaggle run renders as "No report available", which looks
# exactly like a failed run.
# ---------------------------------------------------------------------------


def test_report_falls_back_to_the_newest_kaggle_artifacts():
    body = _function_source("_report_base_dir")
    # Local results always win, so local behaviour is unchanged.
    assert 'Path("cache") / "company_profile.json"' in body
    # Then the newest Kaggle artifact directory that actually has a profile.
    assert 'Path("cache") / "kaggle"' in body
    assert "company_profile.json" in body
    assert "st_mtime" in body


def test_render_report_uses_the_resolved_base_dir():
    body = _function_source("render_report")
    assert "_report_base_dir()" in body
    # The old hardcoded pair must be gone, or the fallback is dead code.
    assert 'report_dir = Path("cache/report")' not in body
    assert 'profile_path = Path("cache/company_profile.json")' not in body
