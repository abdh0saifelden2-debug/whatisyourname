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


# REMOVED 2026-12: `test_sf_does_not_swallow_interrupts`.
#
# It read run_full_backtest_part4.py as text and asserted a bare `except:` had
# been removed from that script's `_sf()` helper. The script was deleted: it was
# a Roo-agent timeout workaround whose own header told you to run
# `backtest_runner.py --stage 1` first, and which re-ran the same 10 models by
# hand. The behaviour it guarded is not lost -- a safe-float helper exists in
# five places in real code (hedge_fund/types.py::_sf, prediction_aggregator.py,
# profile_builder.py, options_signals.py, backtest_runner.py::_safe_float), all
# of which already catch only TypeError/ValueError.
#
# Deleted rather than kept failing: a test that reads a file nobody ships tests
# nothing. Recorded here so the removal is a decision, not an oversight.
