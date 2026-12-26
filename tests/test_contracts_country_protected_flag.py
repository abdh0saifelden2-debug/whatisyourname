"""R319: eighty-fourth contract -- `compute_country_protected_flag`, the three ways a
company is shielded from the country-survival weight shift.

The docstring states the rule and its inputs: "A company is considered
'country-protected' ... if ANY of: Sector is in the ``strategic_sectors`` config list;
``market_cap > market_cap_gdp_threshold * gdp_current_usd``; Emergency rate cut exceeds
threshold in lookback window", and returns "Integer series: 1 = protected, 0 = not
protected."

Measured and pinned (every case run against the real function with an explicit config,
so the YAML is not read and the LLM path stays inert):

* the flag is an **integer series named `country_protected_flag`** with the input's
  length and index, values 0/1 only;
* **a strategic sector turns the ENTIRE series on** (`[1,1,1,1]`), and the match is
  **case- and whitespace-insensitive** (`"  DEFENSE "` matches `"defense"`);
* **nothing is triggered by absence**: a frame with no macro columns and a
  non-strategic sector returns all zeros (the documented "defaulting to 0");
* the **market-cap test is strict and needs BOTH columns**: `2e9` against
  `0.001 * 1e12 = 1e9` fires, exactly `1e9` does not, a NaN `gdp_current_usd` does not,
  and `market_cap` alone (no `gdp_current_usd`) does not;
* the **emergency rate cut needs the whole lookback**: `emergency_rate_cut_months=3`
  becomes `shift(63)`, so a 4-row frame cannot fire it at all (measured `[0,0,0,0]`) and
  an 80-row frame fires on the cut row only (`[0,0,0,1]` at the tail);
* the **LLM supplement is cached per `sector:country` key** and a cached `False` keeps
  the sector non-strategic -- pinned by seeding `_llm_strategic_cache`, so no network
  call happens.

The discriminating case is the strict `>` on the market-cap test: a body using `>=`
still satisfies "a 0/1 series of the right length" and would mark a company that sits
exactly on the threshold as protected. That body is refused by the clause.

NOT pinned here: whether the LLM supplement should be consulted at all, and what it
answers -- R316's fuzzy protection and this flag both read a static sector list, and
the LLM is a live call by design (`_check_strategic_sector_via_llm`, non-blocking,
returns False on any failure).
"""

from __future__ import annotations

import pandas as pd

from operator1.analysis.survival_mode import (
    _llm_strategic_cache,
    compute_country_protected_flag,
)
from operator1.contracts import Contract, ContractViolation

_INDEX = pd.date_range("2024-01-01", periods=4, freq="D")
_LONG_INDEX = pd.date_range("2024-01-01", periods=80, freq="D")

_CONFIG = {
    "strategic_sectors": ["defense", "Energy"],
    "market_cap_gdp_threshold": 0.001,
    "emergency_rate_cut_threshold": 2.0,
    "emergency_rate_cut_months": 3,
}
_NO_STRATEGIC = {**_CONFIG, "strategic_sectors": []}


def _frame(**columns: list[float]) -> pd.DataFrame:
    return pd.DataFrame(columns, index=_INDEX)


def _ensures_protected(args, kwargs, result) -> bool:
    df = args[0]
    sector = (args[1] if len(args) > 1 else kwargs.get("target_sector", "")) or ""
    config = args[2] if len(args) > 2 else kwargs.get("config")
    if not isinstance(result, pd.Series):
        return False
    if result.name != "country_protected_flag":
        return False
    if len(result) != len(df) or not result.index.equals(df.index):
        return False
    if not set(result.unique()) <= {0, 1}:
        return False
    if not isinstance(config, dict):
        return True  # the YAML path is not re-read here; shape only
    # rule 1: a strategic sector turns the whole series on
    strategic = [str(s).lower().strip() for s in config.get("strategic_sectors", [])]
    if sector.lower().strip() in strategic and sector.strip():
        return bool((result == 1).all())
    # rule 2: the market-cap test is STRICT, and needs both columns present and non-NaN
    if "market_cap" in df.columns and "gdp_current_usd" in df.columns:
        threshold = config.get("market_cap_gdp_threshold", 0.001)
        mc = df["market_cap"]
        gdp = df["gdp_current_usd"]
        expected = (mc.notna() & gdp.notna() & (mc > threshold * gdp)).astype(int)
        # only where rule 3 (the rate cut) cannot also fire
        if "lending_interest_rate" not in df.columns and sector.strip() == "":
            return bool((result.reset_index(drop=True) == expected.reset_index(drop=True)).all())
    # rule 3 cannot be checked without re-deriving the shift; the shape is the rule here
    return True


_CASES = (
    (_frame(x=[1.0, 2.0, 3.0, 4.0]), "defense", _CONFIG),
    (_frame(x=[1.0, 2.0, 3.0, 4.0]), "  DEFENSE ", _CONFIG),
    (_frame(x=[1.0, 2.0, 3.0, 4.0]), "", _NO_STRATEGIC),
    (_frame(market_cap=[2e9] * 4, gdp_current_usd=[1e12] * 4), "", _NO_STRATEGIC),
    (_frame(market_cap=[1e9] * 4, gdp_current_usd=[1e12] * 4), "", _NO_STRATEGIC),
    (_frame(market_cap=[float("nan")] * 4, gdp_current_usd=[1e12] * 4), "", _NO_STRATEGIC),
    (_frame(market_cap=[1e15] * 4), "", _NO_STRATEGIC),
    (_frame(lending_interest_rate=[5.0, 5.0, 5.0, 2.0]), "", _NO_STRATEGIC),
)

PROTECTED_CONTRACT = Contract(
    name="compute_country_protected_flag",
    requires=None,
    ensures=_ensures_protected,
    cases=_CASES,
)


def test_the_protected_flag_contract_holds():
    assert PROTECTED_CONTRACT.check(compute_country_protected_flag) == len(_CASES)


def test_a_strategic_sector_turns_the_whole_series_on():
    got = compute_country_protected_flag(_frame(x=[1.0, 2.0, 3.0, 4.0]), "defense", _CONFIG)
    assert list(got) == [1, 1, 1, 1]
    assert got.name == "country_protected_flag"


def test_the_sector_match_ignores_case_and_surrounding_space():
    got = compute_country_protected_flag(_frame(x=[1.0, 2.0, 3.0, 4.0]), "  DEFENSE ", _CONFIG)
    assert list(got) == [1, 1, 1, 1], "a padded/uppercase strategic sector was not matched"


def test_an_empty_sector_never_fires_and_never_calls_the_llm():
    got = compute_country_protected_flag(_frame(x=[1.0, 2.0, 3.0, 4.0]), "", _NO_STRATEGIC)
    assert list(got) == [0, 0, 0, 0]


def test_the_market_cap_test_is_strict_and_needs_both_columns():
    fires = _frame(market_cap=[2e9] * 4, gdp_current_usd=[1e12] * 4)
    assert list(compute_country_protected_flag(fires, "", _NO_STRATEGIC)) == [1, 1, 1, 1]
    on_the_line = _frame(market_cap=[1e9] * 4, gdp_current_usd=[1e12] * 4)
    assert list(compute_country_protected_flag(on_the_line, "", _NO_STRATEGIC)) == [0, 0, 0, 0], (
        "a company exactly on the threshold was marked protected"
    )
    no_gdp = _frame(market_cap=[float("nan")] * 4, gdp_current_usd=[1e12] * 4)
    assert list(compute_country_protected_flag(no_gdp, "", _NO_STRATEGIC)) == [0, 0, 0, 0]
    cap_only = _frame(market_cap=[1e15] * 4)
    assert list(compute_country_protected_flag(cap_only, "", _NO_STRATEGIC)) == [0, 0, 0, 0]


def test_the_rate_cut_needs_the_full_lookback_window():
    """`emergency_rate_cut_months=3` is a `shift(63)`: a 4-row frame cannot fire it."""
    short = _frame(lending_interest_rate=[5.0, 5.0, 5.0, 2.0])
    assert list(compute_country_protected_flag(short, "", _NO_STRATEGIC)) == [0, 0, 0, 0]
    long_rates = pd.DataFrame({"lending_interest_rate": [5.0] * 79 + [2.0]}, index=_LONG_INDEX)
    got = compute_country_protected_flag(long_rates, "", _NO_STRATEGIC)
    assert list(got.tail(4)) == [0, 0, 0, 1], "the 3-point cut 63 rows earlier did not fire"


def test_a_cached_llm_answer_decides_a_non_listed_sector():
    """The supplement is cached per `sector:country`; a cached False keeps it non-strategic."""
    frame = _frame(x=[1.0, 2.0, 3.0, 4.0])
    _llm_strategic_cache["zzz:"] = False
    try:
        assert list(compute_country_protected_flag(frame, "zzz", _NO_STRATEGIC)) == [0, 0, 0, 0]
        _llm_strategic_cache["zzz:"] = True
        assert list(compute_country_protected_flag(frame, "zzz", _NO_STRATEGIC)) == [1, 1, 1, 1]
    finally:
        _llm_strategic_cache.pop("zzz:", None)


def test_the_contract_refuses_a_body_that_treats_the_threshold_as_inclusive():
    def inclusive_threshold(df, target_sector="", config=None):
        """Uses `>=` on the market-cap test: marks a company exactly on the line."""
        on_the_line = _frame(market_cap=[1e9] * len(df), gdp_current_usd=[1e12] * len(df))
        out = compute_country_protected_flag(df, target_sector, config)
        if "market_cap" in df.columns:
            out = out.copy()
            out.loc[on_the_line.index] = 1
        return out

    frame = _frame(market_cap=[1e9] * 4, gdp_current_usd=[1e12] * 4)
    try:
        PROTECTED_CONTRACT.check(inclusive_threshold)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the inclusive-threshold body.
        pass
    else:
        raise AssertionError("the clause accepted a body that used >= on the threshold")
    # and the rule stated directly: the real function answers 0 on the line
    assert list(compute_country_protected_flag(frame, "", _NO_STRATEGIC)) == [0, 0, 0, 0]
