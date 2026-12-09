"""Tests for restricted unpickling.

The load-bearing test is :func:`test_real_pipeline_state_round_trips`: a
restricted loader that cannot read our own checkpoints would break resume, and
that failure would only surface at resume time -- the worst possible moment.
Every other test here is about refusing the wrong thing.
"""

from __future__ import annotations

import pickle
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from operator1 import safe_pickle
from operator1.safe_pickle import (
    RestrictedUnpickler,
    RestrictedUnpicklingError,
    load_trusted,
    restricted_load,
)


def _write(obj, tmp_path: Path) -> Path:
    path = tmp_path / "obj.pkl"
    with open(path, "wb") as handle:
        pickle.dump(obj, handle)
    return path


# --------------------------------------------------------------------------
# It must load what we actually persist
# --------------------------------------------------------------------------


def test_real_pipeline_state_round_trips(tmp_path, monkeypatch):
    """A real checkpoint must load through the restricted loader, unchanged.

    This is the test that makes the allowlist safe to trust: if a type is
    missing, this fails here rather than at resume time after a long run.
    """
    monkeypatch.setenv("OP1_RUN_STATE_DIR", str(tmp_path / "telem"))
    from operator1.pipeline_state import PipelineState

    state = PipelineState(
        market_id="us_sec_edgar", company="CO", end_date="2024-12-31", output_dir=str(tmp_path)
    )
    state.cache = pd.DataFrame({"close": [1.0, 2.0]}, index=pd.date_range("2024-01-01", periods=2))
    state.target_profile = {"name": "Co", "nested": {"x": 1.5}, "tags": ["a", "b"]}
    state.weights = {"valuation": 0.2}
    state.save("1")

    loaded = restricted_load(tmp_path / "state_1.pkl")

    assert loaded["target_profile"] == {"name": "Co", "nested": {"x": 1.5}, "tags": ["a", "b"]}
    assert loaded["weights"] == {"valuation": 0.2}


def test_project_dataclass_round_trips(tmp_path):
    """Our own result dataclasses must pass the allowlist."""
    from operator1.features.frequency_resampler import ResampledCache

    obj = ResampledCache(
        cache=pd.DataFrame({"a": [1.0]}),
        frequency="Q",
        label="Quarterly",
        n_periods=1,
        lookback_years=2.0,
        is_partial_last_period=False,
        original_daily_rows=1,
        resampled_rows=1,
        data_source="raw",
    )
    path = _write(obj, tmp_path)

    loaded = restricted_load(path)

    assert loaded.frequency == "Q"
    assert list(loaded.cache.columns) == ["a"]


# --------------------------------------------------------------------------
# It must refuse the wrong thing
# --------------------------------------------------------------------------


class _Dangerous:
    """A global whose module is not on the allowlist."""

    def __reduce__(self):
        # `os.system` is a classic pickle payload; it must be refused.
        import os

        return (os.system, ("echo pwned",))


def test_disallowed_global_is_refused(tmp_path):
    """A pickle naming an off-allowlist callable must raise, by name."""
    path = _write(_Dangerous(), tmp_path)

    with pytest.raises(RestrictedUnpicklingError) as excinfo:
        restricted_load(path)

    message = str(excinfo.value)
    # `os.system` pickles as the concrete `posix.system` / `nt.system`, so match
    # the callable rather than the abstract module path.
    assert "system" in message
    assert "allowlist" in message
    assert "OP1_UNSAFE_PICKLE" in message, "the error must say how to opt out"


def test_refusal_does_not_silently_retry_unsafely(tmp_path, monkeypatch):
    """Qlib's rule: never fall back to the unrestricted loader on failure.

    A silent fallback would make the restriction decorative.
    """
    monkeypatch.delenv("OP1_UNSAFE_PICKLE", raising=False)
    path = _write(_Dangerous(), tmp_path)

    with pytest.raises(RestrictedUnpicklingError):
        restricted_load(path)


def test_allowlist_accepts_known_prefixes():
    assert safe_pickle._is_allowed("operator1.models.walk_forward", "Segments")
    assert safe_pickle._is_allowed("pandas.core.frame", "DataFrame")
    assert safe_pickle._is_allowed("numpy", "ndarray")
    assert safe_pickle._is_allowed("builtins", "set")


def test_allowlist_rejects_unknown_prefixes():
    assert not safe_pickle._is_allowed("os", "system")
    assert not safe_pickle._is_allowed("subprocess", "Popen")
    # A prefix must match at a dot boundary, not as a bare substring.
    assert not safe_pickle._is_allowed("operator1_evil", "Thing")


# --------------------------------------------------------------------------
# Escape hatches
# --------------------------------------------------------------------------


def test_env_escape_hatch_loads_with_a_warning(tmp_path, monkeypatch):
    monkeypatch.setenv("OP1_UNSAFE_PICKLE", "1")
    path = _write({"ok": 1}, tmp_path)

    with pytest.warns(UserWarning):
        loaded = restricted_load(path)
    assert loaded == {"ok": 1}


def test_load_trusted_warns_every_time(tmp_path):
    path = _write({"ok": 1}, tmp_path)

    with pytest.warns(UserWarning):
        assert load_trusted(path) == {"ok": 1}
    with pytest.warns(UserWarning):
        assert load_trusted(path) == {"ok": 1}


def test_file_object_is_accepted(tmp_path):
    path = _write({"ok": 2}, tmp_path)
    with open(path, "rb") as handle:
        assert RestrictedUnpickler(handle).load() == {"ok": 2}


def test_default_path_writing_still_works(tmp_path):
    """A plain dict round-trips; the loader is not stricter than it needs to be."""
    path = tmp_path / "d.pkl"
    with tempfile.TemporaryDirectory() as d:
        del d
    with open(path, "wb") as handle:
        pickle.dump({"a": [1, 2, 3], "b": ("x", None)}, handle)
    assert restricted_load(path) == {"a": [1, 2, 3], "b": ("x", None)}
