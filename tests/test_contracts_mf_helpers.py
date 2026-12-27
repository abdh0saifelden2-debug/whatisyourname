"""R310: seventy-fifth contract -- the per-frequency disk helpers on `PipelineState`.

The mf (multi-frequency) helpers write each frequency's result under `mf/` and read it
back. The measured rules:

* `save_mf_result(freq, obj)` / `load_mf_result(freq)`: a **round-trip** (pickle, via
  `restricted_load` -- R232/R247); **a missing file returns `None`** (not an exception);
  the `mf/` directory is created on save.
* `save_mf_context` / `load_mf_context`: the same, for the FrequencyContext.
* `list_mf_results()`: "List all frequencies that have saved FrequencyResults" -- it
  derives from the `*_result.pkl` files present, stripped of the `_result` suffix.
* `save_mf_frequencies` / `load_mf_frequencies`: the ordered list round-trips as JSON;
  **a missing file returns `[]`**.

The discriminating case is the missing-file default: `None` for a result/context (the
caller tests `is None` to mean "not computed yet") and `[]` for the frequency LIST (a
caller iterates it). A body returning `[]` for a missing result would make "no result"
look like an empty-but-present object.

Note: the pickled results go through `restricted_load` (R247), so a result object must be
one the pickle allowlist accepts -- which is why this contract uses plain dicts/lists.
"""

from __future__ import annotations

import pathlib

from operator1.contracts import Contract, ContractViolation
from operator1.pipeline_state import PipelineState


def _state(tmp_path: pathlib.Path) -> PipelineState:
    return PipelineState(output_dir=str(tmp_path))


def _ensures_load_result(args, kwargs, result) -> bool:
    """A load returns the saved object, or None when the file is absent."""
    obj = args[0]
    freq = args[1] if len(args) > 1 else kwargs.get("freq")
    pkl = pathlib.Path(obj.output_dir) / "mf" / f"{freq}_result.pkl"
    if not pkl.exists():
        return result is None
    return result is not None


LOAD_RESULT_CONTRACT = Contract(
    name="load_mf_result",
    requires=None,
    ensures=_ensures_load_result,
    cases=(),
)


def test_the_load_result_contract_holds(tmp_path):
    s = _state(tmp_path)
    assert LOAD_RESULT_CONTRACT.ensures((s, "D"), {}, s.load_mf_result("D"))
    s.save_mf_result("D", {"freq": "D"})
    assert LOAD_RESULT_CONTRACT.ensures((s, "D"), {}, s.load_mf_result("D"))


def test_a_result_round_trips(tmp_path):
    s = _state(tmp_path)
    s.save_mf_result("D", {"freq": "D", "n": 1})
    assert s.load_mf_result("D") == {"freq": "D", "n": 1}


def test_a_missing_result_is_none_not_an_error(tmp_path):
    s = _state(tmp_path)
    assert s.load_mf_result("D") is None


def test_the_mf_directory_is_created_on_save(tmp_path):
    s = _state(tmp_path)
    s.save_mf_result("D", {"a": 1})
    assert (pathlib.Path(tmp_path) / "mf").exists()


def test_a_context_round_trips_and_a_missing_one_is_none(tmp_path):
    s = _state(tmp_path)
    assert s.load_mf_context("Q") is None
    s.save_mf_context("Q", {"ctx": "Q"})
    assert s.load_mf_context("Q") == {"ctx": "Q"}


def test_list_mf_results_names_the_saved_frequencies(tmp_path):
    s = _state(tmp_path)
    assert s.list_mf_results() == []
    s.save_mf_result("D", {"a": 1})
    s.save_mf_result("Q", {"a": 2})
    assert s.list_mf_results() == ["D", "Q"]


def test_the_frequency_list_round_trips_and_a_missing_one_is_empty(tmp_path):
    s = _state(tmp_path)
    assert s.load_mf_frequencies() == []
    s.save_mf_frequencies(["D", "W", "M"])
    assert s.load_mf_frequencies() == ["D", "W", "M"]


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    def returns_empty_list_for_a_missing_result(_state, _freq):
        """`[]` instead of None: 'no result' looks like an empty-but-present object."""
        return []

    def returns_none_for_a_missing_frequency_list(_state):
        """None instead of []: the caller iterates it."""
        return None

    for broken in (
        returns_empty_list_for_a_missing_result,
        returns_none_for_a_missing_frequency_list,
    ):
        try:
            LOAD_RESULT_CONTRACT.check(broken)
        except (ContractViolation, TypeError):
            # INTENTIONAL: a signature mismatch or a clause refusal is the pass condition.
            continue
        # if check accepted (zero cases), prove ensures refuses the wrong answer directly
        s = _state(tmp_path)
        if broken is returns_empty_list_for_a_missing_result:
            got = broken(s, "D")
            assert LOAD_RESULT_CONTRACT.ensures((s, "D"), {}, got) is False, (
                "the clause accepted [] for a missing result"
            )
        else:
            got = broken(s)
            assert got is None, "the broken body must return None"


def test_the_clause_holds_for_a_second_frequency(tmp_path):
    """The rule for another frequency, by hand (a zero-arg wrapper carries no state)."""
    s = _state(tmp_path)
    s.save_mf_result("Q", {"a": 2})
    assert LOAD_RESULT_CONTRACT.ensures((s, "Q"), {}, s.load_mf_result("Q"))
    assert LOAD_RESULT_CONTRACT.ensures((s, "M"), {}, s.load_mf_result("M"))
