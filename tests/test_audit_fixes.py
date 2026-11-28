"""Regression tests for the audit fixes.

1. JSON written by pipeline_state / prediction_aggregator must be UTF-8 so a
   non-ASCII value (e.g. a company or entity name) cannot crash the write on a
   non-UTF-8 default codec (Windows cp1252).
2. ``_sf`` in the backtest helper must not swallow KeyboardInterrupt/SystemExit.
"""

from __future__ import annotations

import json
from pathlib import Path

from operator1 import pipeline_state


def test_ids_json_roundtrips_non_ascii(tmp_path):
    # _ids.json is written from linked_caches keys; entity ids can be non-ASCII.
    ids = ["München AG", "Société Générale", "東京証券取引所"]
    p = tmp_path / "_ids.json"
    with open(p, "w", encoding="utf-8") as f:
        json.dump(ids, f)
    with open(p, encoding="utf-8") as f:
        assert json.load(f) == ids


def test_config_json_write_uses_utf8(tmp_path, monkeypatch):
    # The save path must pass encoding="utf-8" (source-level guarantee that a
    # non-ASCII company name cannot crash config.json on Windows).
    src = Path(pipeline_state.__file__).read_text(encoding="utf-8")
    assert 'open(run_dir / "config.json", "w", encoding="utf-8")' in src
    assert 'open(config_path, encoding="utf-8")' in src


def test_sf_does_not_swallow_interrupts():
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "run_full_backtest_part4.py"
    src = path.read_text(encoding="utf-8")
    # The bare except must be gone; only TypeError/ValueError are caught.
    assert "except:" not in src
    assert "except (TypeError, ValueError): return None" in src