"""Tests for the handler layer: the Qlib-shaped surface over the cache.

These pin the behaviour that is *new* -- the data keys, the processor ordering,
the contract check, and the orchestrator that replaced ``main.py`` Step 4.

The risk this file exists for: the orchestrator performs two injections
(``shares_outstanding`` from the profile, ``market_cap`` from the product) that
nothing else does. ``shares_outstanding`` is absent from every statement frame,
so dropping the step silently breaks market cap, PE, EV, fcf_yield and the
cash-adequacy survival floor. Every guard below is a direct check on that.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.steps import cache_handler as ch


def daily() -> pd.DataFrame:
    idx = pd.bdate_range("2023-01-02", periods=300)
    rng = np.random.default_rng(5)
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


def statement() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2023-03-31", "2023-06-30"]),
            "filing_date": pd.to_datetime(["2023-05-05", "2023-08-04"]),
            "revenue": [100.0, 200.0],
        }
    )


def built(**kwargs) -> ch.MergeResult:
    base = daily()
    return ch.build_daily(
        base.index,
        {"income_statement": statement()},
        base=base,
        entity_id="T",
        **kwargs,
    )


# ---------------------------------------------------------------------------
# build_daily: the injections that nothing else performs


def test_shares_outstanding_is_injected_from_the_profile():
    result = built(target_profile={"shares_outstanding": 1_000_000.0})
    assert "shares_outstanding" in result.frame.columns
    assert result.frame["shares_outstanding"].iloc[-1] == 1_000_000.0


def test_market_cap_is_computed_from_close_and_shares():
    result = built(target_profile={"shares_outstanding": 1_000_000.0})
    assert "market_cap" in result.frame.columns
    expected = result.frame["close"] * result.frame["shares_outstanding"]
    pd.testing.assert_series_equal(result.frame["market_cap"], expected, check_names=False)


def test_absent_profile_does_not_invent_shares_outstanding():
    """No profile value means no column -- never a fabricated 0."""
    result = built(target_profile=None)
    assert "shares_outstanding" not in result.frame.columns
    assert "market_cap" not in result.frame.columns


def test_non_positive_shares_are_rejected():
    result = built(target_profile={"shares_outstanding": 0})
    assert "shares_outstanding" not in result.frame.columns


def test_existing_shares_outstanding_is_not_overwritten():
    base = daily()
    base["shares_outstanding"] = 42.0
    result = ch.build_daily(
        base.index,
        {"income_statement": statement()},
        base=base,
        target_profile={"shares_outstanding": 999.0},
    )
    assert (result.frame["shares_outstanding"] == 42.0).all()


def test_unparseable_shares_value_is_ignored_not_fatal():
    result = built(target_profile={"shares_outstanding": "not-a-number"})
    assert "shares_outstanding" not in result.frame.columns


def test_build_daily_preserves_the_point_in_time_rule():
    result = built()
    assert result.pit_safe is True
    assert result.leaked_days == 0
    assert result.frame["revenue"].first_valid_index() == pd.Timestamp("2023-05-05")


def test_build_daily_with_no_statements_still_returns_the_spine():
    base = daily()
    result = ch.build_daily(base.index, {}, base=base)
    assert result.frame.shape[0] == 300
    assert "close" in result.frame.columns


# ---------------------------------------------------------------------------
# trim_to_window


def test_trim_passthrough_when_end_date_is_none():
    frame = daily()
    assert ch.trim_to_window(frame, None, 2.0) is frame


def test_trim_narrows_to_the_window():
    frame = daily()
    out = ch.trim_to_window(frame, "2023-06-30", 0.5)
    assert len(out) < len(frame)
    assert out.index.min() >= pd.Timestamp("2023-06-30") - pd.Timedelta(days=int(0.5 * 365) + 1)
    assert out.index.max() <= pd.Timestamp("2023-06-30")


# ---------------------------------------------------------------------------
# Data keys and processors


def test_fetch_raw_returns_exactly_what_was_built():
    base = daily()
    handler = ch.CacheHandler().build(base.index, {"income_statement": statement()}, base=base)
    pd.testing.assert_frame_equal(handler.fetch("raw"), handler.fetch("infer"), check_exact=True)


def test_unknown_data_key_is_a_clear_error():
    base = daily()
    handler = ch.CacheHandler().build(base.index, {}, base=base)
    with pytest.raises(ValueError, match="data_key"):
        handler.fetch("nonsense")


def test_learn_layer_has_missing_flags_and_infer_does_not():
    base = daily()
    base.loc[base.index[:3], "close"] = np.nan
    handler = ch.CacheHandler().build(base.index, {}, base=base)
    assert "is_missing_close" in handler.fetch("learn").columns
    assert "is_missing_close" not in handler.fetch("infer").columns


def test_processors_run_in_order_and_are_named():
    base = daily()
    handler = ch.CacheHandler()
    handler.build(base.index, {}, base=base)
    handler.add_processor(ch.MissingFlagsProcessor())
    handler.add_processor(ch.EnrichmentProcessor())
    assert handler.processors == ["add_missing_flags", "enrich_cache_with_indicators"]
    assert "is_missing_open" in handler.fetch("infer").columns


def test_enrichment_processor_merges_macro_columns():
    base = daily()
    macro = pd.DataFrame({"gdp_growth": np.full(len(base), 2.5)}, index=base.index)
    handler = ch.CacheHandler()
    handler.build(base.index, {}, base=base)
    handler.add_processor(ch.EnrichmentProcessor(macro_aligned=macro))
    assert "gdp_growth" in handler.fetch("infer").columns


def test_empty_handler_fetch_raises_a_useful_error():
    with pytest.raises(ValueError, match="no data"):
        ch.CacheHandler().fetch("raw")


# ---------------------------------------------------------------------------
# Contract check


def test_assert_contract_warns_and_returns_unknown_columns():
    base = daily()
    base["mystery_column_xyz"] = 1.0
    handler = ch.CacheHandler().build(base.index, {}, base=base)
    unknown = handler.assert_contract()
    assert "mystery_column_xyz" in unknown


def test_assert_contract_never_raises_on_a_clean_frame():
    base = daily()
    handler = ch.CacheHandler().build(base.index, {}, base=base)
    assert handler.assert_contract() == []


# ---------------------------------------------------------------------------
# Delegation: the handler must equal the module functions it exposes
#
# The originals these were proven against have been removed; the byte-equality
# proof is recorded in the commit that added this module. What still matters --
# and is checked here -- is that the handler's methods do not diverge from the
# module-level functions that remain in ``cache_handler``.


@pytest.mark.parametrize("frequency", ["D", "W", "M", "Q", "S", "A"])
def test_handler_resample_equals_the_module_function(frequency):
    base = daily()
    handler = ch.CacheHandler().build(base.index, {}, base=base)
    a = ch.resample_cache_to_frequency(base, frequency)
    b = handler.resample(frequency)
    pd.testing.assert_frame_equal(a.cache, b.cache, check_exact=True)
    assert a.n_periods == b.n_periods


def test_handler_separate_equals_the_module_function():
    stmt = statement()
    handler = ch.CacheHandler(market_id="us_sec_edgar")
    a = ch.separate_by_period_type(stmt, market_id="us_sec_edgar")
    b = handler.separate(stmt)
    assert list(a.keys()) == list(b.keys())
    for key in a:
        pd.testing.assert_frame_equal(a[key], b[key], check_exact=True)


def test_handler_native_frequency_equals_the_module_function():
    stmt = statement()
    assert ch.CacheHandler().native_frequency(income_df=stmt) == (
        ch.detect_native_filing_frequency(income_df=stmt)
    )


def test_handler_build_from_filings_equals_the_module_function():
    stmt = statement()
    quotes = daily().reset_index(names="date")
    a = ch.build_cache_from_raw_filings(income_df=stmt, quotes_df=quotes, frequency="Q")
    b = ch.CacheHandler().build_from_filings(income_df=stmt, quotes_df=quotes, frequency="Q")
    pd.testing.assert_frame_equal(a.cache, b.cache, check_exact=True)


# ---------------------------------------------------------------------------
# Persistence


def test_persist_writes_the_daily_frame(tmp_path):
    base = daily()
    handler = ch.CacheHandler().build(base.index, {}, base=base)
    written = handler.persist(tmp_path)
    assert "target" in written
    assert written["target"].exists()
    back = pd.read_parquet(written["target"])
    assert back.shape == base.shape


def test_persist_does_not_clobber_cache_parquet(tmp_path):
    """The state checkpoint owns ``cache.parquet``; the handler must not touch it."""
    (tmp_path / "cache.parquet").write_bytes(b"sentinel")
    base = daily()
    handler = ch.CacheHandler().build(base.index, {}, base=base)
    handler.persist(tmp_path)
    assert (tmp_path / "cache.parquet").read_bytes() == b"sentinel"


def test_summary_reports_layers_and_merge():
    base = daily()
    handler = ch.CacheHandler(entity_id="X", market_id="us_sec_edgar")
    handler.build(base.index, {"income_statement": statement()}, base=base)
    summary = handler.summary()
    assert summary["entity_id"] == "X"
    # 5 OHLCV columns plus the merged `revenue` column.
    assert summary["raw_shape"] == (300, 6)
    assert summary["merge"]["pit_safe"] is True
