"""Tests for the structured model-run log.

The value of this module is that model outcomes become queryable instead of
being trapped in log strings, so the tests check exactly that: failures are
findable, timings aggregate, and a damaged file does not lose good records.
"""

from __future__ import annotations

import json

import pytest

from operator1 import model_run_log as mrl


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "runs.jsonl"


def test_record_and_read_roundtrip(log_path):
    mrl.record_run(
        model="fit_ets",
        variable="close",
        frequency="D",
        ok=True,
        seconds=0.4,
        n_obs=160,
        path=log_path,
    )
    runs = mrl.read_runs(log_path)
    assert len(runs) == 1
    r = runs[0]
    assert r["model"] == "fit_ets"
    assert r["ok"] is True
    assert r["seconds"] == 0.4
    assert r["n_obs"] == 160
    assert r["schema_version"] == mrl.SCHEMA_VERSION


def test_failures_are_queryable(log_path):
    """The whole point: 'which models failed?' must be a filter, not a regex."""
    mrl.record_run(model="fit_ets", ok=True, path=log_path)
    mrl.record_failure(model="fit_lstm", error="PyTorch not installed", path=log_path)
    mrl.record_failure(model="fit_transformer", error="requires torch", path=log_path)

    runs = mrl.read_runs(log_path)
    failures = [r for r in runs if not r["ok"]]
    assert {r["model"] for r in failures} == {"fit_lstm", "fit_transformer"}
    assert failures[0]["error"]


def test_summarise_aggregates_per_model(log_path):
    mrl.record_run(model="fit_ets", seconds=0.4, path=log_path)
    mrl.record_run(model="fit_ets", seconds=0.6, path=log_path)
    mrl.record_failure(model="fit_ets", error="boom", path=log_path)

    s = mrl.summarise(mrl.read_runs(log_path))
    b = s["by_model"]["fit_ets"]
    assert b["attempts"] == 3
    assert b["failures"] == 1
    assert b["seconds_mean"] == pytest.approx(0.5)
    assert b["errors"] == ["boom"]


def test_a_torn_line_does_not_lose_earlier_records(log_path):
    """A crash mid-append must cost one line, not the whole file."""
    mrl.record_run(model="a", path=log_path)
    mrl.record_run(model="b", path=log_path)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write('{"model": "c", "ok": tr')  # truncated write

    runs = mrl.read_runs(log_path)
    assert [r["model"] for r in runs] == ["a", "b"]


def test_missing_file_is_empty_not_an_error(log_path):
    assert mrl.read_runs(log_path) == []
    assert mrl.summarise([])["n_records"] == 0


def test_unwritable_path_never_raises(tmp_path):
    """Measurement must not be able to abort a run."""
    blocked = tmp_path / "a_file"
    blocked.write_text("x", encoding="utf-8")
    mrl.record_run(model="fit_ets", path=blocked / "nested" / "runs.jsonl")


def test_nan_metric_does_not_become_zero(tmp_path, log_path):
    """summarise() stores nan for unmeasured; a nan must survive as nan."""
    import math

    mrl.record_run(model="m", metrics={"rmse": float("nan")}, path=log_path)
    r = mrl.read_runs(log_path)[0]
    assert math.isnan(r["metrics"]["rmse"])


def test_clear_removes_the_file(log_path):
    mrl.record_run(model="m", path=log_path)
    mrl.clear(log_path)
    assert not log_path.exists()
    mrl.clear(log_path)  # idempotent


def test_appends_are_valid_json_lines(log_path):
    for i in range(3):
        mrl.record_run(model=f"m{i}", path=log_path)
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3
    for line in lines:
        json.loads(line)  # must not raise
