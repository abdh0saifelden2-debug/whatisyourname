"""Tests for checkpoint serialization: the exclusion policy and the salvage net.

## What is pinned here, and why

Two separate things live in `PipelineState.save()`, and they had different
levels of evidence before this file existed:

1. **The exclusion policy** — 13 attributes deliberately kept out of the state
   pickle. Verified: all 13 exist on a fresh instance, so none is a stale name
   that silently does nothing. A fresh state has 97 attributes; 84 persist.

2. **The salvage net** — when an attribute cannot be pickled, `save()` clones the
   object, nulls the offending sub-attributes, and keeps the rest. Measured: it
   fires for **none** of the 72 result dataclasses under `operator1/models`, and
   not for `ForwardPassResult` either (that type's `__getstate__` strips its
   fitted models first). A forced control does reach it.

The second point is why these tests exist. A safety net that is never exercised
by real data is exactly the kind of code that rots silently — someone "cleans it
up", or it breaks in a refactor, and nobody notices until a checkpoint fails on
Kaggle at 2am. These tests force the path deliberately.
"""

from __future__ import annotations

import json
import pickle
from pathlib import Path

import pandas as pd
import pytest

from operator1.pipeline_state import PipelineState


@pytest.fixture
def state(tmp_path: Path, monkeypatch) -> PipelineState:
    monkeypatch.setenv("OP1_RUN_STATE_DIR", str(tmp_path / "telemetry"))
    return PipelineState(
        market_id="us_sec_edgar",
        company="CO",
        end_date="2024-12-31",
        output_dir=str(tmp_path / "run"),
    )


def _load_state_dict(state: PipelineState, sub_stage: str = "1") -> dict:
    path = Path(state.output_dir) / f"state_{sub_stage}.pkl"
    with open(path, "rb") as handle:
        return pickle.load(handle)


# --------------------------------------------------------------------------
# The exclusion policy
# --------------------------------------------------------------------------


def test_every_excluded_name_exists_on_a_fresh_instance(state):
    """A typo in the exclusion list would silently do nothing.

    This is the check that makes the list trustworthy: if someone adds
    ``"cash_flows_df"`` (an actual typo for ``cashflow_df``), the dataset would
    quietly be pickled instead of excluded, and the failure would be a giant
    checkpoint rather than an error.
    """
    missing = [name for name in state.PICKLE_EXCLUDED if not hasattr(state, name)]

    assert not missing, f"PICKLE_EXCLUDED names not present on PipelineState: {missing}"


def test_excluded_names_are_not_pickled(state):
    """None of the excluded names may appear in the state file."""
    state.cache = pd.DataFrame({"close": [1.0, 2.0]})
    state.income_df = pd.DataFrame({"revenue": [10.0]})
    state.target_profile = {"name": "Co"}

    state.save("1")
    persisted = _load_state_dict(state)

    leaked = sorted(state.PICKLE_EXCLUDED & set(persisted))
    assert not leaked, f"excluded attributes reached the pickle: {leaked}"


def test_secrets_never_reach_disk(state):
    """Credentials must not be serialized even as empty placeholders."""
    state._secrets = {"GEMINI_API_KEY": "sk-must-not-be-written"}
    state.target_profile = {"name": "Co"}

    state.save("1")
    raw = (Path(state.output_dir) / "state_1.pkl").read_bytes()

    assert b"sk-must-not-be-written" not in raw


def test_non_excluded_attributes_are_pickled(state):
    """The policy must not be over-broad: ordinary state has to survive."""
    state.target_profile = {"name": "Co", "sector": "Tech"}
    state.weights = {"valuation": 0.2}
    state.source_frequencies = {"income": "quarterly"}

    state.save("1")
    persisted = _load_state_dict(state)

    assert persisted["target_profile"] == {"name": "Co", "sector": "Tech"}
    assert persisted["weights"] == {"valuation": 0.2}
    assert persisted["source_frequencies"] == {"income": "quarterly"}


def test_large_frames_go_to_parquet_not_pickle(state):
    """Excluded frames are written separately, so nothing is actually lost."""
    state.income_df = pd.DataFrame({"revenue": [1.0, 2.0]})

    state.save("1")

    run_dir = Path(state.output_dir)
    assert (run_dir / "income_df.parquet").exists()
    with open(run_dir / "state_1.pkl", "rb") as handle:
        assert "income_df" not in pickle.load(handle)


# --------------------------------------------------------------------------
# The salvage net -- forced, because real data never reaches it
# --------------------------------------------------------------------------


class _Holder:
    """Mimics a result dataclass: a __dict__ where one entry cannot pickle."""

    def __init__(self, unpicklable: bool = True) -> None:
        self.total_days = 42
        self.predictions_log = [{"x": 1}]
        if unpicklable:
            # A lambda cannot be pickled, which is the whole point.
            self.model = lambda value: value


def test_salvage_keeps_the_object_and_nulls_the_bad_attribute(state):
    """The forced path: object survives, offending attribute becomes None."""
    state.adaptive_thresholds = _Holder()

    state.save("1")
    persisted = _load_state_dict(state)

    kept = persisted["adaptive_thresholds"]
    assert kept is not None, "the object should be salvaged, not dropped"
    assert kept.total_days == 42, "picklable attributes must survive"
    assert kept.predictions_log == [{"x": 1}]
    assert kept.model is None, "the unpicklable attribute should be nulled"


def test_salvage_logs_what_it_stripped(state, caplog):
    """A silent salvage would hide that a checkpoint lost data."""
    import logging

    state.adaptive_thresholds = _Holder()

    with caplog.at_level(logging.INFO, logger="operator1.pipeline_state"):
        state.save("1")

    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "Salvaged" in messages
    assert "adaptive_thresholds" in messages


def test_salvage_is_not_needed_for_clean_objects(state, caplog):
    """A picklable object must take the normal path, with no salvage notice."""
    import logging

    state.adaptive_thresholds = _Holder(unpicklable=False)

    with caplog.at_level(logging.INFO, logger="operator1.pipeline_state"):
        state.save("1")

    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "Salvaged" not in messages


def test_fully_unpicklable_attribute_is_skipped_not_fatal(state):
    """An object with no __dict__ to salvage must not abort the save."""

    class NoDict:
        __slots__ = ()

        def __reduce__(self):
            raise pickle.PicklingError("cannot pickle this")

    state.adaptive_thresholds = NoDict()
    state.weights = {"valuation": 0.2}

    state.save("1")  # must not raise

    persisted = _load_state_dict(state)
    assert persisted["weights"] == {"valuation": 0.2}


# --------------------------------------------------------------------------
# Round trip through the real loader
# --------------------------------------------------------------------------


def test_save_then_load_from_round_trips(state, monkeypatch):
    """The public path: save, then load_from, and read the values back."""
    state.target_profile = {"name": "Co", "shares_outstanding": 1e9}
    state.weights = {"valuation": 0.2}
    state.save("2")

    loaded = PipelineState.load_from("2", run_dir=state.output_dir)

    assert loaded.target_profile["name"] == "Co"
    assert loaded.weights == {"valuation": 0.2}


def test_config_json_records_the_sub_stage(state):
    """config.json is the human-readable companion; keep it correct."""
    state.save("3")

    cfg = json.loads((Path(state.output_dir) / "config.json").read_text(encoding="utf-8"))
    assert cfg["sub_stage_completed"] == "3"
    assert cfg["company"] == "CO"


def test_config_json_omits_provenance_when_absent(state):
    """Absent provenance must leave no key, rather than a null."""
    state.save("1")

    cfg = json.loads((Path(state.output_dir) / "config.json").read_text(encoding="utf-8"))
    assert "provenance" not in cfg


def test_config_json_includes_provenance_when_set(state):
    state.provenance = {"git_commit": "abc123", "git_dirty": True}
    state.save("1")

    cfg = json.loads((Path(state.output_dir) / "config.json").read_text(encoding="utf-8"))
    assert cfg["provenance"]["git_commit"] == "abc123"


def test_excluded_policy_is_a_named_class_constant():
    """The policy must be discoverable, not a literal buried in save()."""
    assert isinstance(PipelineState.PICKLE_EXCLUDED, frozenset)
    assert len(PipelineState.PICKLE_EXCLUDED) == 13
    assert "_secrets" in PipelineState.PICKLE_EXCLUDED
    assert "cache" in PipelineState.PICKLE_EXCLUDED


def test_save_creates_the_run_directory_when_absent(tmp_path, monkeypatch):
    """A first save into a non-existent directory must work."""
    monkeypatch.setenv("OP1_RUN_STATE_DIR", str(tmp_path / "t"))
    target = tmp_path / "not" / "yet" / "created"

    state = PipelineState(market_id="m", company="C", output_dir=str(target))
    state.target_profile = {"name": "Co"}
    state.save("1")

    assert (target / "state_1.pkl").exists()
