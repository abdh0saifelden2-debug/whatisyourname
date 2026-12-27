"""R280: forty-sixth contract -- `freq_constants.get_horizons` and `should_skip`.

Two table lookups that decide which horizons a frequency reports and whether a model is
skipped at that frequency.

* `get_horizons(freq)`: "Return the horizon label -> period count map for the frequency",
  and an UNKNOWN frequency falls back to the **daily** map (measured: `'ZZ'` gives the D
  horizons, not `{}` or an exception);
* `should_skip(model, freq)`: "Check if a model should be skipped at the current
  frequency" -- a membership test in `SKIP_AT_FREQ[model]`, and a model with no entry
  returns False (not skipped).

The clause pins the fallback (unknown frequency -> daily horizons), the exact daily and
quarterly maps, and that `should_skip` is a pure membership test against the published
table. The discriminating case is the fallback: a body returning `{}` for an unknown
frequency would look fine for every known one.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.freq_constants import (
    HORIZON_PERIODS,
    SKIP_AT_FREQ,
    get_horizons,
    should_skip,
)

_FREQS = tuple(HORIZON_PERIODS)


def _ensures_horizons(args, kwargs, result) -> bool:
    freq = args[0] if args else kwargs.get("freq")
    if not isinstance(result, dict):
        return False
    if not result or not all(isinstance(k, str) and isinstance(v, int) for k, v in result.items()):
        return False
    # an unknown or None frequency falls back to the DAILY map
    if freq is None or freq not in HORIZON_PERIODS:
        return result == HORIZON_PERIODS["D"]
    return result == HORIZON_PERIODS[freq]


HORIZONS_CONTRACT = Contract(
    name="get_horizons",
    requires=None,
    ensures=_ensures_horizons,
    cases=tuple((f,) for f in (*_FREQS, "ZZ", "", None)),
)


def test_the_horizons_contract_holds():
    assert HORIZONS_CONTRACT.check(get_horizons) == len(HORIZONS_CONTRACT.cases)


def test_the_daily_horizons_are_the_published_map():
    assert get_horizons("D") == {"1d": 1, "5d": 5, "21d": 21, "252d": 252}


def test_the_quarterly_horizons_are_periods_not_days():
    assert get_horizons("Q") == {"1p": 1, "short": 2, "medium": 4, "long": 8}


def test_an_unknown_frequency_falls_back_to_the_daily_map():
    """The discriminating case: not `{}`, not an exception."""
    for bad in ("ZZ", "", None, "no_such_freq"):
        assert get_horizons(bad) == HORIZON_PERIODS["D"], repr(bad)


def test_every_published_frequency_has_a_non_empty_map():
    for freq in _FREQS:
        got = get_horizons(freq)
        assert got, freq
        assert all(v >= 1 for v in got.values()), (freq, got)


def test_should_skip_is_a_membership_test_against_the_table():
    for model, freqs in SKIP_AT_FREQ.items():
        for freq in _FREQS:
            assert should_skip(model, freq) is (freq in freqs), (model, freq)


def test_a_model_with_no_skip_entry_is_not_skipped():
    for freq in _FREQS:
        assert should_skip("a_model_not_in_the_table", freq) is False, freq


def test_the_contract_refuses_two_broken_bodies():
    def empty_on_unknown(freq=None):
        """Returns `{}` for an unknown frequency instead of the daily map."""
        if freq in HORIZON_PERIODS:
            return HORIZON_PERIODS[freq]
        return {}

    def daily_for_everything(freq=None):
        """Ignores the frequency entirely: quarterly gets day horizons."""
        return HORIZON_PERIODS["D"]

    for broken in (empty_on_unknown, daily_for_everything):
        try:
            HORIZONS_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_horizons, HORIZONS_CONTRACT)
    assert wrapped("D") == HORIZON_PERIODS["D"]
    assert getattr(wrapped, "__wrapped__", None) is get_horizons
