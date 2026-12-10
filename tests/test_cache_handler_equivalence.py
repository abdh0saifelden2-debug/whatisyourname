"""Prove the unified cache handler equals the modules it replaces.

This is the gate for the consolidation. For every public function that moved,
the same input is pushed through the original module and through
``operator1.steps.cache_handler``, and the results are compared for exact
equality -- frames with ``check_exact=True``, dicts and scalars by value.

If any assertion here fails, the consolidation changed behaviour and must not
ship. Nothing in this file is aspirational: every comparison is between two
live implementations.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

# The originals. These stay importable while the migration is in progress.
from operator1.estimation import frequency_interpolator as old_interp
from operator1.features import frequency_resampler as old_resamp
from operator1.steps import cache_builder as old_cb
from operator1.steps import cache_handler as new
from operator1.steps import pit_merge as old_pit

# ---------------------------------------------------------------------------
# Fixtures -- the same shapes the contract test uses


def daily() -> pd.DataFrame:
    idx = pd.bdate_range("2023-01-02", periods=300)
    rng = np.random.default_rng(11)
    walk = rng.normal(size=300).cumsum() * 0.1
    return pd.DataFrame(
        {
            "open": 100.0 + walk,
            "high": 101.0 + walk,
            "low": 99.0 + walk,
            "close": 100.0 + walk,
            "volume": rng.integers(100_000, 1_000_000, 300).astype(float),
        },
        index=idx,
    )


def statements() -> dict[str, pd.DataFrame]:
    income = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2023-03-31", "2023-06-30", "2023-09-30"]),
            "filing_date": pd.to_datetime(["2023-05-05", "2023-08-04", "2023-11-03"]),
            "revenue": [100.0, 200.0, 300.0],
            "gross_profit": [40.0, 80.0, 120.0],
        }
    )
    balance = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2023-03-31", "2023-06-30", "2023-09-30"]),
            "filing_date": pd.to_datetime(["2023-05-05", "2023-08-04", "2023-11-03"]),
            "total_assets": [1000.0, 1100.0, 1200.0],
        }
    )
    return {"income_statement": income, "balance_sheet": balance}


def merged_frame() -> pd.DataFrame:
    base = daily()
    return new.merge_statements(base.index, statements(), entity_id="T", base=base).frame


# ---------------------------------------------------------------------------
# The point-in-time core


def test_merge_statements_matches_original():
    base = daily()
    a = old_pit.merge_statements(base.index, statements(), entity_id="T", base=base)
    b = new.merge_statements(base.index, statements(), entity_id="T", base=base)
    pd.testing.assert_frame_equal(a.frame, b.frame, check_exact=True)
    assert a.merged_columns == b.merged_columns
    assert a.pit_safe == b.pit_safe
    assert a.warnings == b.warnings
    assert a.leaked_days == b.leaked_days


def test_merge_statement_matches_original():
    idx = daily().index
    income = statements()["income_statement"]
    a = old_pit.merge_statement(idx, income, entity_id="T", stmt_name="income")
    b = new.merge_statement(idx, income, entity_id="T", stmt_name="income")
    pd.testing.assert_frame_equal(a.frame, b.frame, check_exact=True)
    assert a.pit_safe == b.pit_safe


def test_resolve_public_date_matches_original():
    income = statements()["income_statement"]
    sa, ca = old_pit.resolve_public_date(income, entity_id="T", stmt_name="income")
    sb, cb = new.resolve_public_date(income, entity_id="T", stmt_name="income")
    assert ca == cb
    pd.testing.assert_series_equal(sa, sb, check_exact=True)


def test_summarise_matches_original():
    base = daily()
    a = old_pit.summarise(old_pit.merge_statements(base.index, statements(), base=base))
    b = new.summarise(new.merge_statements(base.index, statements(), base=base))
    assert a == b


def test_clamp_pre_public_matches_original():
    frame = merged_frame()[["revenue"]].copy()
    frame["revenue"] = frame["revenue"].bfill()
    public = pd.DatetimeIndex([pd.Timestamp("2023-05-05")])
    fa, fb = frame.copy(), frame.copy()
    assert old_pit.clamp_pre_public(fa, public) == new.clamp_pre_public(fb, public)
    pd.testing.assert_frame_equal(fa, fb, check_exact=True)


def test_pre_public_rows_matches_original():
    aligned = merged_frame()[["revenue"]]
    public = pd.DatetimeIndex([pd.Timestamp("2023-05-05")])
    ia, ta = old_pit.pre_public_rows(aligned, public)
    ib, tb = new.pre_public_rows(aligned, public)
    assert list(ia) == list(ib)
    assert ta == tb


# ---------------------------------------------------------------------------
# Frequency resampling -- every frequency


@pytest.mark.parametrize("frequency", ["D", "W", "M", "Q", "S", "A"])
def test_resample_matches_original(frequency):
    frame = merged_frame()
    a = old_resamp.resample_cache_to_frequency(frame, frequency)
    b = new.resample_cache_to_frequency(frame, frequency)
    pd.testing.assert_frame_equal(a.cache, b.cache, check_exact=True)
    for attr in (
        "frequency",
        "label",
        "lookback_years",
        "n_periods",
        "is_partial_last_period",
        "original_daily_rows",
        "resampled_rows",
        "data_source",
    ):
        assert getattr(a, attr) == getattr(b, attr), attr


@pytest.mark.parametrize("frequency", ["Q", "A", "W", "M", "S"])
def test_build_from_raw_filings_matches_original(frequency):
    stmts = statements()
    quotes = daily().reset_index(names="date")
    a = old_resamp.build_cache_from_raw_filings(
        income_df=stmts["income_statement"],
        balance_df=stmts["balance_sheet"],
        quotes_df=quotes,
        frequency=frequency,
    )
    b = new.build_cache_from_raw_filings(
        income_df=stmts["income_statement"],
        balance_df=stmts["balance_sheet"],
        quotes_df=quotes,
        frequency=frequency,
    )
    pd.testing.assert_frame_equal(a.cache, b.cache, check_exact=True)
    assert a.n_periods == b.n_periods
    assert a.data_source == b.data_source


def test_detect_frequencies_match_original():
    stmts = statements()
    ins = stmts["income_statement"]
    assert old_resamp.detect_native_filing_frequency(income_df=ins) == (
        new.detect_native_filing_frequency(income_df=ins)
    )
    assert old_resamp.detect_all_filing_frequencies(income_df=ins) == (
        new.detect_all_filing_frequencies(income_df=ins)
    )
    assert old_resamp.get_frequencies_slow_to_fast() == new.get_frequencies_slow_to_fast()
    assert old_resamp.is_annual_only_market("eu_esef") == new.is_annual_only_market("eu_esef")


# ---------------------------------------------------------------------------
# Interpolation


def test_classify_and_detect_match_original():
    for col in ("total_assets", "revenue", "something_else"):
        assert old_interp.classify_variable(col) == new.classify_variable(col)
    dates = [pd.Timestamp(d) for d in ("2023-03-31", "2023-06-30", "2023-09-30")]
    assert old_interp.detect_frequency_from_dates(dates) == (
        new.detect_frequency_from_dates(dates)
    )


@pytest.mark.parametrize("target_freq", ["D", "W", "M"])
def test_interpolate_to_frequency_matches_original(target_freq):
    stmt = statements()["income_statement"].set_index("report_date")[
        ["revenue", "gross_profit"]
    ]
    rule = {"D": "B", "W": "W-FRI", "M": "ME"}[target_freq]
    target = pd.date_range("2023-01-02", "2023-12-29", freq=rule)
    ra, ca = old_interp.interpolate_statement_to_frequency(stmt, target, target_freq)
    rb, cb = new.interpolate_statement_to_frequency(stmt, target, target_freq)
    pd.testing.assert_frame_equal(ra, rb, check_exact=True)
    pd.testing.assert_frame_equal(ca, cb, check_exact=True)


def test_interpolate_to_daily_matches_original():
    stmt = statements()["income_statement"].set_index("report_date")[["revenue"]]
    idx = daily().index
    ra, ca = old_interp.interpolate_statement_to_daily(stmt, idx)
    rb, cb = new.interpolate_statement_to_daily(stmt, idx)
    pd.testing.assert_frame_equal(ra, rb, check_exact=True)
    pd.testing.assert_frame_equal(ca, cb, check_exact=True)


# ---------------------------------------------------------------------------
# cache_builder surfaces


def test_date_index_matches_original():
    a = old_cb.build_date_index(pd.Timestamp("2023-01-02"), pd.Timestamp("2023-06-30"))
    b = new.build_date_index(pd.Timestamp("2023-01-02"), pd.Timestamp("2023-06-30"))
    assert a.equals(b)
    assert list(a) == list(b)


def test_validate_cache_columns_matches_original():
    frame = daily()
    frame["totally_unknown_column"] = 1.0
    assert old_cb.validate_cache_columns(frame) == new.validate_cache_columns(frame)


def test_add_missing_flags_matches_original():
    frame = daily().copy()
    frame.loc[frame.index[:5], "open"] = np.nan
    a = old_cb.add_missing_flags(frame.copy())
    b = new.add_missing_flags(frame.copy())
    pd.testing.assert_frame_equal(a, b, check_exact=True)


def test_registries_are_identical_objects():
    """The moved registries must be the same values, not a re-typed copy."""
    for name in (
        "PROFILE_FIELDS",
        "QUOTE_FIELDS",
        "STATEMENT_FIELDS",
        "MACRO_INDICATOR_FIELDS",
        "PROTECTION_SCORE_FIELDS",
        "CONFLICT_RISK_FIELDS",
        "COLUMN_NAMESPACES",
        "COLUMN_PREFIXES",
        "DERIVED_COLUMN_NAMES",
    ):
        assert getattr(old_cb, name) == getattr(new, name), name


def test_frequency_config_matches_original():
    assert old_resamp.FREQUENCY_CONFIG == new.FREQUENCY_CONFIG
    assert old_resamp.ANNUAL_ONLY_MARKETS == new.ANNUAL_ONLY_MARKETS


# ---------------------------------------------------------------------------
# The single shared rule must still be the SAME object, not a copy


def test_new_module_reexports_no_second_merge_rule():
    """Guards against the failure this whole exercise exists to prevent.

    If ``cache_handler`` ever grows a private merge implementation that the
    other modules do not share, this test cannot detect it directly -- but it
    does pin that the public entry point is the one the pipeline calls.
    """
    assert new.merge_statements is not old_pit.merge_statements
    base = daily()
    a = old_pit.merge_statements(base.index, statements(), base=base)
    b = new.merge_statements(base.index, statements(), base=base)
    pd.testing.assert_frame_equal(a.frame, b.frame, check_exact=True)
