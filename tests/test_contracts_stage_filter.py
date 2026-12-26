"""R269: thirty-fifth contract -- `stages/runner._filter_substages`, the range filter.

The docstring states the rule and the reason:

    "Filter registry to include sub-stages between start and end (inclusive).
     Returns an empty list if the spec matches nothing, preventing accidental execution
     of all stages on typos like ``--stage foo``."

Measured behaviour on a registry of stage ids:

| spec  | selected                                  |
|-------|-------------------------------------------|
| `3`   | `['3', '3.1', '3.2']` (a whole stage)     |
| `3-4` | `['3', '3.1', '3.2', '4', '4.1']`         |
| `all` | the whole registry                        |
| `foo` | `[]`  -- the typo guard                   |
| `9`   | `[]`  (no such stage)                     |
| `4.1-4.1` | `['4.1']`                             |

So the contract is: the selected list is always a CONTIGUOUS SLICE of the registry,
in registry order; a `None`/`None` start+end returns everything; and a spec that matches
nothing returns `[]` (never the full registry). The last is the discriminating half: a
body that fell back to "run everything" on a typo is the accident the docstring names.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.stages.runner import _filter_substages, _parse_stage_spec

_REGISTRY_IDS = ["1", "2", "3", "3.1", "3.2", "4", "4.1", "5"]


def _registry():
    """A registry of (sub_id, no-op callable) pairs -- only the ids matter here."""
    return [(i, lambda _state: None) for i in _REGISTRY_IDS]


def _ids(spec: str) -> list[str]:
    start, end = _parse_stage_spec(spec)
    return [sub for sub, _fn in _filter_substages(_registry(), start, end)]


def _ensures_filter(args, kwargs, result) -> bool:
    registry = args[0]
    start = args[1] if len(args) > 1 else kwargs.get("start")
    end = args[2] if len(args) > 2 else kwargs.get("end")
    if not isinstance(result, list):
        return False
    # 1. every returned entry is a registry entry, in registry order, contiguous
    ids = [sub for sub, _fn in result]
    full = [sub for sub, _fn in registry]
    if start is None and end is None:
        return result == registry
    # a real spec (not both None) that matches nothing must give an EMPTY list, never
    # the whole registry -- that is the typo guard. So a full-registry answer for a
    # concrete spec is only legitimate when the spec's range really spans everything.
    if result == registry and not (start in ("1", "all") or end == "5"):
        return False
    # the selection must be a contiguous run of the registry's ids
    if not ids:
        return True  # the "matches nothing" case
    try:
        first = full.index(ids[0])
    except ValueError:
        return False
    return full[first : first + len(ids)] == ids


FILTER_CONTRACT = Contract(
    name="_filter_substages",
    requires=None,
    ensures=_ensures_filter,
    cases=(
        (_registry(), None, None),
        (_registry(), "3", "3"),
        (_registry(), "3", "4"),
        (_registry(), "4.1", "4.1"),
        (_registry(), "foo", "foo"),
        (_registry(), "9", "9"),
    ),
)


def test_the_filter_contract_holds():
    assert FILTER_CONTRACT.check(_filter_substages) == len(FILTER_CONTRACT.cases)


def test_a_single_stage_spec_selects_the_whole_stage():
    assert _ids("3") == ["3", "3.1", "3.2"]


def test_a_range_is_inclusive_at_both_ends():
    assert _ids("3-4") == ["3", "3.1", "3.2", "4", "4.1"]
    assert _ids("4.1-4.1") == ["4.1"]


def test_all_selects_everything():
    assert _ids("all") == _REGISTRY_IDS


def test_a_spec_that_matches_nothing_returns_empty_not_everything():
    """The typo guard: `--stage foo` must run NOTHING, not the whole pipeline."""
    for spec in ("foo", "9", "no-such-stage"):
        assert _ids(spec) == [], spec


def test_the_selection_is_always_a_contiguous_slice_in_registry_order():
    for spec in ("3", "3-4", "2-3.2", "1-5", "4.1-4.1"):
        got = _ids(spec)
        first = _REGISTRY_IDS.index(got[0])
        assert _REGISTRY_IDS[first : first + len(got)] == got, (spec, got)


def test_a_typo_on_the_end_also_returns_empty():
    """`3-9`: the start matches, the end does not -- and the result is still empty."""
    assert _ids("3-9") == []


def test_the_contract_refuses_two_broken_bodies():
    def falls_back_to_everything_on_a_miss(registry, start=None, end=None):
        """The defect the docstring names: a typo runs the whole registry."""
        got = _filter_substages(registry, start, end)
        return registry if got == [] else got

    def returns_a_non_contiguous_subset(registry, start=None, end=None):
        """Drops the middle of the range: not a slice any more."""
        got = _filter_substages(registry, start, end)
        return got[::2]

    for broken in (falls_back_to_everything_on_a_miss, returns_a_non_contiguous_subset):
        try:
            FILTER_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_filter_substages, FILTER_CONTRACT)
    got = wrapped(_registry(), "3", "3")
    assert [s for s, _f in got] == ["3", "3.1", "3.2"]
    assert getattr(wrapped, "__wrapped__", None) is _filter_substages
