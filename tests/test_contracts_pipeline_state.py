"""R261: twenty-seventh contract -- `pipeline_state.PipelineState.PICKLE_EXCLUDED`.

The class states its own rule, and the numbers in it:

    "Attributes excluded from the state pickle ... declared here rather than inline in
     `save()` so the policy has one home and a name.
     Verified: all 13 exist on a fresh instance, so none is a stale name that silently
     does nothing. A fresh state has 97 attributes; 84 persist."

That "stale name that silently does nothing" is the failure this pins: a typo in the
exclusion list would leave the named attribute NOT excluded -- and if it is a client or
a credential, it lands in the pickle on disk. So the clause is:

* **every name in `PICKLE_EXCLUDED` exists on a fresh `PipelineState`** (no stale name);
* **no excluded name is a small picklable value** that was excluded by accident -- the
  two groups are "large frames" and "live clients/credentials", so the credentials
  (`_secrets`, `_llm_client`, `_pit_client`) MUST be in the set;
* **`save()` actually skips them**: a persisted dict built by `save()` must not contain
  any excluded name (checked by reading back the file it writes).

The last is the discriminating one: a body that built the dict from `__dict__` without
consulting `PICKLE_EXCLUDED` would still satisfy "the set has 13 names".
"""

from __future__ import annotations

import pickle

from operator1.contracts import Contract, checked
from operator1.pipeline_state import PipelineState

#: The names the module docstring calls out as "live clients and credentials".
_CREDENTIAL_NAMES = frozenset({"_secrets", "_llm_client", "_pit_client"})

#: The names it calls out as "large frames written to their own parquet files".
_LARGE_FRAME_NAMES = frozenset(
    {
        "cache",
        "income_df",
        "balance_df",
        "cashflow_df",
        "quotes_df",
        "income_freq_groups",
        "balance_freq_groups",
        "cashflow_freq_groups",
        "linked_caches",
        "linked_agg_df",
    }
)


def _ensures_excluded_set(_args, _kwargs, result) -> bool:
    """`PICKLE_EXCLUDED` is a frozenset of names that all exist on a fresh instance."""
    if not isinstance(result, frozenset):
        return False
    if not all(isinstance(n, str) for n in result):
        return False
    fresh = PipelineState()
    return all(hasattr(fresh, name) for name in result)


EXCLUDED_CONTRACT = Contract(
    name="PICKLE_EXCLUDED",
    requires=None,
    ensures=_ensures_excluded_set,
    cases=((),),  # the value is read as an attribute, not called
)


def test_the_exclusion_set_is_a_frozenset_of_existing_attributes():
    """Every name in PICKLE_EXCLUDED exists on a fresh instance (no stale name)."""
    fresh = PipelineState()
    excluded = PipelineState.PICKLE_EXCLUDED
    assert isinstance(excluded, frozenset)
    missing = sorted(n for n in excluded if not hasattr(fresh, n))
    assert missing == [], f"stale names in PICKLE_EXCLUDED: {missing}"
    assert EXCLUDED_CONTRACT.ensures((), {}, excluded)


def test_the_credentials_are_all_excluded():
    """The three live-client/credential names must be in the set: a credential on disk."""
    excluded = PipelineState.PICKLE_EXCLUDED
    for name in _CREDENTIAL_NAMES:
        assert name in excluded, f"{name} is not excluded -- it would be pickled"


def test_the_large_frames_are_all_excluded():
    excluded = PipelineState.PICKLE_EXCLUDED
    for name in _LARGE_FRAME_NAMES:
        assert name in excluded, f"{name} is not excluded -- it would be pickled"


def test_the_set_holds_no_unexplained_name():
    """Every excluded name is either a large frame or a credential; nothing else."""
    excluded = PipelineState.PICKLE_EXCLUDED
    unknown = excluded - _CREDENTIAL_NAMES - _LARGE_FRAME_NAMES
    assert unknown == set(), f"excluded names with no stated reason: {sorted(unknown)}"


def test_the_counts_in_the_docstring_still_hold():
    """`Verified: all 13 exist ... A fresh state has 97 attributes; 84 persist`."""
    fresh = PipelineState()
    excluded = PipelineState.PICKLE_EXCLUDED
    assert len(excluded) == 13, len(excluded)
    assert len(fresh.__dict__) == 97, len(fresh.__dict__)
    assert len(fresh.__dict__) - len(excluded) == 84


def test_save_actually_skips_the_excluded_names(tmp_path):
    """The discriminating half: `save()` must not write an excluded name to the pickle."""
    state = PipelineState(output_dir=str(tmp_path))
    state.market_id = "US"
    state.company = "AAPL"
    # give one excluded attribute a picklable value so a naive save would include it
    state._secrets = {"GEMINI_API_KEY": "k"}  # type: ignore[attr-defined]
    state.save("1.1")

    # find the state pickle the save wrote
    pickles = list(tmp_path.rglob("*state*.pkl")) + list(tmp_path.rglob("*.pkl"))
    assert pickles, f"save() wrote no pickle under {tmp_path}"
    written: dict = {}
    for p in pickles:
        try:
            with open(p, "rb") as fh:
                obj = pickle.load(fh)
        except Exception:
            # INTENTIONAL: a non-state pickle in the directory (e.g. a frame) is not the
            # file under test; skipping it is how this loop finds the state pickle.
            continue
        if isinstance(obj, dict):
            written.update(obj)

    assert written, "no dict was found in the state pickle"
    for name in PipelineState.PICKLE_EXCLUDED:
        assert name not in written, f"{name} was written to the state pickle"
    assert "market_id" in written, "a persisted attribute is missing from the pickle"


def test_the_contract_refuses_a_stale_name():
    """Break the set on purpose: add a name no fresh instance has.

    A stale name is the exact defect the class docstring warns about: it silently
    excludes nothing, so the attribute it was meant to protect is pickled.
    """

    def stale_set() -> frozenset[str]:
        return PipelineState.PICKLE_EXCLUDED | {"_not_a_real_attribute"}

    assert EXCLUDED_CONTRACT.ensures((), {}, stale_set()) is False, (
        "the clause accepted a set containing a name no fresh instance has"
    )


def test_the_wrapper_enforces_the_clause():
    class _Holder:
        PICKLE_EXCLUDED = PipelineState.PICKLE_EXCLUDED

    wrapped = checked(lambda: _Holder.PICKLE_EXCLUDED, EXCLUDED_CONTRACT)
    assert wrapped() is _Holder.PICKLE_EXCLUDED
