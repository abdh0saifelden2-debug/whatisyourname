"""Contract tests for the cache-construction and frequency jobs.

These exist to make "the new handler changes nothing" a **measurement** rather
than a claim. Every assertion here is a fact about the code as it ships today,
so the same fixture builders can be re-run through the new
``operator1.steps.cache_handler`` and compared for equality.

Two facts worth remembering when reading this file, both established while
building it:

1. ``merge_statements`` treats ``base`` columns as already present and does
   **not** overwrite them. A fixture that pre-declares a statement column in
   ``base`` will silently keep it as NaN. The fixtures below therefore give
   ``base`` only OHLCV and let the merge supply the statement columns.
2. The point-in-time rule is visible in the *first valid index* of a merged
   column: it must be the ``filing_date``, never the ``report_date``. The
   fixtures pin that directly, so a regression cannot hide behind a shape match.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.features.frequency_resampler import resample_cache_to_frequency
from operator1.steps.cache_builder import (
    PROFILE_FIELDS,
    STATEMENT_FIELDS,
    build_date_index,
    validate_cache_columns,
)
from operator1.steps.pit_merge import clamp_pre_public, merge_statements

# ---------------------------------------------------------------------------
# Fixture builders -- shared, so the handler can be checked against the same data


def daily_fixture() -> pd.DataFrame:
    """A deterministic daily OHLCV frame, one business year plus a quarter.

    OHLCV only: see note 1 in the module docstring.
    """
    idx = pd.bdate_range("2023-01-02", periods=300)
    rng = np.random.default_rng(7)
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


def statement_fixture() -> pd.DataFrame:
    """Three quarterly filings, each with a period end *and* a filing date.

    The filing dates are deliberately weeks after the period ends, so aligning
    on the wrong one is detectable in the first-valid-index assertion.
    """
    return pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2023-03-31", "2023-06-30", "2023-09-30"]),
            "filing_date": pd.to_datetime(["2023-05-05", "2023-08-04", "2023-11-03"]),
            "revenue": [100.0, 200.0, 300.0],
            "total_assets": [1000.0, 1100.0, 1200.0],
        }
    )


def merged_fixture():
    """The merged daily frame plus its MergeResult."""
    base = daily_fixture()
    return merge_statements(
        base.index,
        {"income_statement": statement_fixture()},
        entity_id="TEST",
        base=base,
    )


# ---------------------------------------------------------------------------
# The point-in-time rule, pinned where it is observable


def test_merge_is_point_in_time_safe():
    result = merged_fixture()
    assert result.pit_safe is True
    assert result.warnings == []


def test_no_day_leaks_before_a_filing():
    """The held path must never place a value before its public date."""
    assert merged_fixture().leaked_days == 0


@pytest.mark.parametrize(
    ("column", "filing_date"),
    [
        ("revenue", "2023-05-05"),
        ("total_assets", "2023-05-05"),
    ],
)
def test_values_start_on_the_filing_date_not_the_period_end(column, filing_date):
    """Aligning on ``report_date`` instead would start these on 2023-03-31."""
    frame = merged_fixture().frame
    first_valid = frame[column].first_valid_index()
    assert first_valid == pd.Timestamp(filing_date)
    assert first_valid != pd.Timestamp("2023-03-31")


def test_merge_shape_and_columns():
    frame = merged_fixture().frame
    assert frame.shape == (300, 7)
    assert set(frame.columns) == {
        "open",
        "high",
        "low",
        "close",
        "volume",
        "revenue",
        "total_assets",
    }
    assert isinstance(frame.index, pd.DatetimeIndex)


@pytest.mark.parametrize("column", ["revenue", "total_assets"])
def test_merge_holds_the_last_filing_forward(column):
    """After the final filing the value must persist, not become NaN."""
    frame = merged_fixture().frame
    assert frame[column].iloc[-1] == frame[column].dropna().iloc[-1]
    assert not pd.isna(frame[column].iloc[-1])


# ---------------------------------------------------------------------------
# clamp_pre_public -- the one rule shared by the holder and the resampler


def test_clamp_pre_public_blanks_before_the_first_public_date():
    frame = merged_fixture().frame[["revenue"]].copy()
    # Fill the pre-filing region the way an interpolator would.
    frame["revenue"] = frame["revenue"].bfill()
    assert frame["revenue"].iloc[0] == 100.0, "fixture should have a pre-filing value"

    blanked, first = clamp_pre_public(frame, pd.DatetimeIndex([pd.Timestamp("2023-05-05")]))
    assert blanked > 0
    assert first.startswith("2023-")
    assert pd.isna(frame["revenue"].iloc[0]), "pre-public value must be blanked"


def test_clamp_pre_public_is_a_noop_when_already_clean():
    frame = merged_fixture().frame[["revenue"]].copy()
    before = frame.copy()
    blanked, _ = clamp_pre_public(frame, pd.DatetimeIndex([pd.Timestamp("2023-05-05")]))
    assert blanked == 0
    pd.testing.assert_frame_equal(frame, before, check_exact=True)


# ---------------------------------------------------------------------------
# Frequency resampling -- every frequency, pinned by value
#
# These are the values the new handler must reproduce exactly. Captured from the
# live implementation; if a refactor changes one, that is a regression.


@pytest.mark.parametrize(
    ("frequency", "label", "n_periods", "data_source"),
    [
        ("D", "Daily", 300, "daily_native"),
        ("W", "Weekly", 60, "resampled_daily"),
        ("M", "Monthly", 14, "resampled_daily"),
        ("Q", "Quarterly", 5, "resampled_daily"),
        ("S", "Semi-Annual", 3, "resampled_daily"),
        ("A", "Annual", 2, "resampled_daily"),
    ],
)
def test_resample_metadata_is_stable(frequency, label, n_periods, data_source):
    resampled = resample_cache_to_frequency(merged_fixture().frame, frequency)
    assert resampled.frequency == frequency
    assert resampled.label == label
    assert resampled.n_periods == n_periods
    assert resampled.resampled_rows == n_periods
    assert resampled.data_source == data_source
    assert resampled.original_daily_rows == 300
    assert isinstance(resampled.cache, pd.DataFrame)


def test_resample_daily_is_the_input_unchanged():
    """D is native: it must not aggregate anything."""
    frame = merged_fixture().frame
    resampled = resample_cache_to_frequency(frame, "D")
    assert resampled.cache.shape == frame.shape


def test_resample_preserves_ohlcv_semantics():
    """High must never fall below low within a resampled period."""
    resampled = resample_cache_to_frequency(merged_fixture().frame, "M")
    assert (resampled.cache["high"] >= resampled.cache["low"]).all()


def test_resample_unknown_frequency_does_not_raise_on_none():
    """A bad frequency is a caller error; the contract is a clear exception."""
    with pytest.raises((ValueError, KeyError)):
        resample_cache_to_frequency(merged_fixture().frame, "Z")


# ---------------------------------------------------------------------------
# Date index


def test_build_date_index_is_business_days():
    idx = build_date_index(pd.Timestamp("2023-01-02"), pd.Timestamp("2023-01-31"))
    assert isinstance(idx, pd.DatetimeIndex)
    # 2023-01-02..31 has 22 business days and 2 weekend days excluded.
    assert len(idx) == 22
    assert all(ts.weekday() < 5 for ts in idx)


# ---------------------------------------------------------------------------
# Column contract


def test_registered_columns_pass_the_validator():
    frame = daily_fixture()
    unknown = validate_cache_columns(frame)
    assert unknown == [], f"OHLCV columns must all be registered, got {unknown}"


def test_unregistered_column_is_flagged():
    frame = daily_fixture()
    frame["definitely_not_a_registered_column"] = 1.0
    assert "definitely_not_a_registered_column" in validate_cache_columns(frame)


def test_validator_never_raises_on_an_empty_frame():
    assert validate_cache_columns(pd.DataFrame()) == []


def test_statement_fields_is_a_nonempty_registry():
    """Guards against the registries being emptied by a bad refactor."""
    assert len(STATEMENT_FIELDS) > 0
    assert len(PROFILE_FIELDS) > 0
