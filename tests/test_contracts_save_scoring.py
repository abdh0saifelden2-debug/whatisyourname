"""R298: sixty-third contract -- `scoring_weights.save_scoring_weights` and its cache.

The docstring: "Save modified scoring weights back to disk. Called from the dashboard
when the user edits parameters." The load-bearing line is the cache invalidation at the
end of the function:

    "# Invalidate cache so next get_scoring_weights() picks up changes
     global _cache
     _cache = None"

Measured on a seeded temp path: the data is written as YAML, `_cache` becomes None, and
the next `get_scoring_weights()` **sees the saved change** (a probe key round-trips).

The discriminating case is **the cache invalidation**: a body that writes the file and
forgets `_cache = None` leaves the dashboard edit invisible until the process restarts --
the exact "reload" contract R297 relies on.

Also pinned: the file is written as YAML that reloads to the SAME dict (round-trip), and a
missing PyYAML is logged and returns rather than raising.
"""

from __future__ import annotations

import pathlib
import shutil

from operator1 import scoring_weights as sw
from operator1.contracts import Contract, checked


def _seeded(tmp_path: pathlib.Path) -> pathlib.Path:
    """A temp copy of the real scoring weights file, so a save never touches the repo."""
    p = tmp_path / "scoring_weights.yml"
    shutil.copy(sw._CONFIG_PATH, p)
    return p


def _ensures_save(_args, _kwargs, result) -> bool:
    """`save_scoring_weights` returns None and leaves the cache invalidated."""
    if result is not None:
        return False
    # after a successful save the cache MUST be None (that is what reload relies on)
    return sw._cache is None


SAVE_CONTRACT = Contract(
    name="save_scoring_weights",
    requires=None,
    ensures=_ensures_save,
    cases=(),
)


def test_the_save_contract_holds(tmp_path):
    original = sw._CONFIG_PATH
    sw._CONFIG_PATH = _seeded(tmp_path)
    try:
        data = sw.get_scoring_weights()
        sw._cache = data  # make sure it is populated before the save
        got = sw.save_scoring_weights(data)
        assert SAVE_CONTRACT.ensures((), {}, got)
    finally:
        sw._CONFIG_PATH = original
        sw._cache = None


def test_the_save_invalidates_the_cache(tmp_path):
    """The one line the docstring comments: `_cache = None` so reload sees the edit."""
    original = sw._CONFIG_PATH
    sw._CONFIG_PATH = _seeded(tmp_path)
    try:
        data = sw.get_scoring_weights()
        assert sw._cache is not None
        sw.save_scoring_weights(data)
        assert sw._cache is None, "the cache was not invalidated after save"
    finally:
        sw._CONFIG_PATH = original
        sw._cache = None


def test_a_saved_change_is_visible_to_the_next_read(tmp_path):
    original = sw._CONFIG_PATH
    sw._CONFIG_PATH = _seeded(tmp_path)
    try:
        data = dict(sw.get_scoring_weights())
        data["_contract_probe"] = {"x": 1}
        sw.save_scoring_weights(data)
        again = sw.get_scoring_weights()
        assert "_contract_probe" in again, "the saved change is invisible after the save"
    finally:
        sw._CONFIG_PATH = original
        sw._cache = None


def test_the_file_round_trips_to_the_same_dict(tmp_path):
    original = sw._CONFIG_PATH
    sw._CONFIG_PATH = _seeded(tmp_path)
    try:
        data = sw.get_scoring_weights()
        sw.save_scoring_weights(data)
        reloaded = sw.get_scoring_weights()
        assert reloaded == data, "the saved YAML does not reload to the same dict"
    finally:
        sw._CONFIG_PATH = original
        sw._cache = None


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    def saves_without_invalidating(data: dict) -> None:
        """Writes the file and leaves the cache stale: the edit is invisible."""
        with open(tmp_path / "x.yml", "w", encoding="utf-8") as fh:
            fh.write("a: 1\n")
        # no _cache = None
        return None

    def returns_something(data: dict) -> bool:
        """Returns a value where the documented signature is -> None."""
        return True

    sw._cache = {"stale": True}
    try:
        got = saves_without_invalidating({})
        assert SAVE_CONTRACT.ensures((), {}, got) is False, "the stale-cache body was accepted"

        got2 = returns_something({})
        assert SAVE_CONTRACT.ensures((), {}, got2) is False, "a non-None return was accepted"
    finally:
        sw._cache = None


def test_a_missing_pyyaml_is_logged_not_raised(monkeypatch):
    """The `except ImportError` logs and returns -- logging must never break a save."""
    import builtins
    import logging

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "yaml":
            raise ImportError("no yaml")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    logger = logging.getLogger("operator1.scoring_weights")
    records: list[logging.LogRecord] = []

    class _Cap(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    cap = _Cap()
    logger.addHandler(cap)
    try:
        sw.save_scoring_weights({})  # must not raise
        assert any("PyYAML" in r.getMessage() or "cannot save" in r.getMessage() for r in records)
    finally:
        logger.removeHandler(cap)


def test_the_wrapper_enforces_the_clause(tmp_path):
    original = sw._CONFIG_PATH
    sw._CONFIG_PATH = _seeded(tmp_path)
    try:
        data = sw.get_scoring_weights()

        def run() -> None:
            return sw.save_scoring_weights(data)

        wrapped = checked(run, SAVE_CONTRACT)
        assert wrapped() is None
        assert getattr(wrapped, "__wrapped__", None) is run
    finally:
        sw._CONFIG_PATH = original
        sw._cache = None
