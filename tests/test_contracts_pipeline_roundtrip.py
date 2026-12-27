"""R299: sixty-fourth contract -- `PipelineState.save` / `load_from`, the checkpoint round-trip.

The class docstring: "Mutable state bag passed between pipeline sub-stages." The rules
measured on a real save/load round trip:

* a **declared** attribute survives: `market_id` and `company` (written to `config.json`)
  and the persisted state pickle keys are restored by `load_from(sub_stage, run_dir)`;
* an attribute **NOT on a fresh instance is NOT restored** -- the load loop is
  `if hasattr(self, k): setattr(self, k, v)`, so a key in the pickle that the fresh
  instance does not already have is skipped. That is a deliberate whitelist: a corrupted
  or hostile pickle cannot add attributes (and the pickle is loaded through
  `restricted_load`, R232/R247);
* the **excluded** attributes (`PICKLE_EXCLUDED`, R261) come back as their fresh default
  (e.g. `cache` is None), never from the pickle.

The discriminating case is the hasattr whitelist: a body doing `setattr(self, k, v)`
unconditionally passes the round trip for declared attributes and lets the pickle inject
arbitrary attributes.

Note: `PipelineState.save` writes many files; this uses a temp `output_dir` so the repo
is never touched.
"""

from __future__ import annotations

from operator1.contracts import Contract, checked
from operator1.pipeline_state import PipelineState


def _ensures_round_trip(_args, _kwargs, result) -> bool:
    """`load_from` returns a PipelineState."""
    return isinstance(result, PipelineState)


ROUND_TRIP_CONTRACT = Contract(
    name="load_from",
    requires=None,
    ensures=_ensures_round_trip,
    cases=(),
)


def test_the_round_trip_contract_holds(tmp_path):
    state = PipelineState(output_dir=str(tmp_path))
    state.market_id = "US"
    state.company = "AAPL"
    state.save("1.1")
    loaded = PipelineState.load_from("1.1", str(tmp_path))
    assert ROUND_TRIP_CONTRACT.ensures((), {}, loaded)


def test_the_declared_config_attributes_survive(tmp_path):
    state = PipelineState(output_dir=str(tmp_path))
    state.market_id = "US"
    state.company = "AAPL"
    state.save("1.1")
    loaded = PipelineState.load_from("1.1", str(tmp_path))
    assert loaded.market_id == "US"
    assert loaded.company == "AAPL"


def test_an_excluded_attribute_comes_back_as_its_fresh_default(tmp_path):
    """`PICKLE_EXCLUDED` (R261) is never restored from the pickle."""
    state = PipelineState(output_dir=str(tmp_path))
    state.market_id = "US"
    state.save("1.1")
    loaded = PipelineState.load_from("1.1", str(tmp_path))
    assert loaded.cache is None, "the excluded cache came back from the pickle"


def test_an_unknown_pickle_key_cannot_add_an_attribute(tmp_path):
    """The `if hasattr(self, k)` whitelist: a fresh instance has no `notes`, so it is skipped.

    Measured: setting `state.notes = 'keepme'` before the save does NOT come back after
    the load -- the load only restores attributes the fresh instance already declares.
    """
    state = PipelineState(output_dir=str(tmp_path))
    state.notes = "keepme"  # type: ignore[attr-defined]  # not a declared attribute
    state.save("1.1")
    loaded = PipelineState.load_from("1.1", str(tmp_path))
    assert not hasattr(loaded, "notes"), (
        "the load restored an attribute the fresh instance does not declare"
    )


def test_load_from_a_missing_dir_gives_a_fresh_state(tmp_path):
    """No checkpoint: a fresh PipelineState with defaults, not an exception."""
    loaded = PipelineState.load_from("9.9", str(tmp_path / "empty"))
    assert isinstance(loaded, PipelineState)
    assert loaded.market_id == ""


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    def returns_none(_sub_stage: str, _run_dir: str):
        """Returns None instead of a state: the caller dereferences it."""
        return None

    def returns_a_dict(_sub_stage: str, _run_dir: str):
        """Returns a dict, not a PipelineState."""
        return {"market_id": "US"}

    # The Contract has NO cases, so `check()` calls the body zero times (measured: it
    # accepted the broken body). Apply the clause to the RESULT directly instead.
    for broken in (returns_none, returns_a_dict):
        got = broken("1.1", str(tmp_path))
        assert ROUND_TRIP_CONTRACT.ensures((), {}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_wrapper_enforces_the_clause(tmp_path):
    state = PipelineState(output_dir=str(tmp_path))
    state.market_id = "US"
    state.save("1.1")

    def load() -> PipelineState:
        return PipelineState.load_from("1.1", str(tmp_path))

    wrapped = checked(load, ROUND_TRIP_CONTRACT)
    assert isinstance(wrapped(), PipelineState)
    assert getattr(wrapped, "__wrapped__", None) is load
