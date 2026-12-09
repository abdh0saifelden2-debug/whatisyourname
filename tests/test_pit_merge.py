"""Tests for the single point-in-time merge.

There is deliberately **one** policy in ``operator1.steps.pit_merge``: align on
the public date, hold values forward, never interpolate across a period. The
load-bearing tests here are the ones that pin that single policy, because the
bugs this module replaced were all caused by having several.

The measured facts these tests encode, all reproduced before the fix:

1. The interpolating copies filled **89 of 89** days before the first filing,
   and a later filing changed an earlier day's value (513.19 vs 500.00 on
   2023-04-03). That is why interpolation is not reachable from this merge.
2. Aligning on ``report_date`` attaches a statement from its period end, up to a
   quarter before it was public. That was the live default.
3. ``run.py`` hardcoded ``report_date`` and always forwarded it, overriding the
   safe default for every interactive run.
"""

from __future__ import annotations

import inspect
import logging

import pandas as pd
import pytest

from operator1.steps.pit_merge import (
    clamp_pre_public,
    merge_statement,
    merge_statements,
    resolve_public_date,
    summarise,
)


def _stmt(revenue: list[float] | None = None) -> pd.DataFrame:
    """A two-filing statement with both a period end and a filing date."""
    return pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2023-03-31", "2023-06-30"]),
            "filing_date": pd.to_datetime(["2023-05-05", "2023-08-04"]),
            "revenue": revenue if revenue is not None else [100.0, 200.0],
        }
    )


@pytest.fixture
def days() -> pd.DatetimeIndex:
    # Wide enough to contain both filings (2023-05-05 and 2023-08-04); a window
    # ending before the second would silently pass tests that mean to test it.
    return pd.bdate_range("2023-01-02", periods=260)


# --------------------------------------------------------------------------
# One policy, no knobs
# --------------------------------------------------------------------------


def test_merge_statement_has_no_mode_switches():
    """The module must not expose per-call PIT policy switches again.

    ``preferred_date``, ``interpolate`` and ``strict_pit`` used to exist, and
    every combination was a way to get a different answer from the same input.
    That is exactly how six divergent implementations grew. Re-adding any of
    them should fail here first.
    """
    params = set(inspect.signature(merge_statement).parameters)
    forbidden = {"preferred_date", "interpolate", "strict_pit", "market_id"}
    assert not (params & forbidden), f"mode switch re-introduced: {params & forbidden}"


def test_merge_statements_has_no_mode_switches():
    params = set(inspect.signature(merge_statements).parameters)
    forbidden = {"preferred_date", "interpolate", "strict_pit", "market_id"}
    assert not (params & forbidden), f"mode switch re-introduced: {params & forbidden}"


def test_merge_result_has_no_confidence_channel():
    """The confidence-per-column channel existed only for the interpolator."""
    from operator1.steps.pit_merge import MergeResult

    assert "confidence" not in {f.name for f in MergeResult.__dataclass_fields__.values()}


# --------------------------------------------------------------------------
# The PIT property itself
# --------------------------------------------------------------------------


def test_values_never_precede_the_filing(days):
    """A value exists only from its public date forward."""
    r = merge_statement(days, _stmt(), entity_id="T", stmt_name="inc", fields=("revenue",))

    assert r.pit_safe is True
    assert r.leaked_days == 0
    assert r.frame["revenue"].first_valid_index() == pd.Timestamp("2023-05-05")
    # The period end is before the filing date, so nothing may be there.
    assert pd.isna(r.frame.loc["2023-03-31", "revenue"])


def test_values_do_not_exist_before_any_input(days):
    """No statement can produce a value before the series starts."""
    r = merge_statement(days, _stmt(), entity_id="T", stmt_name="inc", fields=("revenue",))
    first = r.frame["revenue"].iloc[0]
    assert first is None or pd.isna(first)


def test_hold_continues_after_the_last_filing(days):
    """After the final filing the last value is carried forward, not dropped."""
    r = merge_statement(days, _stmt(), entity_id="T", stmt_name="inc", fields=("revenue",))
    after = r.frame.loc[r.frame.index > pd.Timestamp("2023-08-04"), "revenue"]
    assert len(after) > 0
    assert (after == 200.0).all()


# --------------------------------------------------------------------------
# The live defect this module exists to remove
# --------------------------------------------------------------------------


def test_report_date_fallback_is_flagged(days):
    """Without a filing date the merge still works, but must be marked unsafe."""
    stmt = _stmt().drop(columns=["filing_date"])
    r = merge_statement(days, stmt, entity_id="T", stmt_name="inc", fields=("revenue",))

    assert r.pit_safe is False
    assert any("report_date" in w for w in r.warnings)
    # And it does attach early -- the leak the flag is warning about.
    assert r.frame["revenue"].first_valid_index() == pd.Timestamp("2023-03-31")


def test_filing_date_is_preferred_over_report_date():
    """When both dates exist, the public one governs."""
    _, used = resolve_public_date(_stmt(), entity_id="T", stmt_name="inc")
    assert used == "filing_date"


def test_all_null_filing_date_falls_back():
    """A present-but-empty ``filing_date`` must not be used as if it were real."""
    stmt = _stmt()
    stmt["filing_date"] = pd.NaT

    _, used = resolve_public_date(stmt, entity_id="T", stmt_name="inc")
    assert used == "report_date"


def test_resolve_public_date_takes_no_preference_argument():
    """The date order is fixed, so there is nothing to prefer."""
    params = set(inspect.signature(resolve_public_date).parameters)
    assert "preferred" not in params


# --------------------------------------------------------------------------
# Degradation -- a bad source must not abort a run
# --------------------------------------------------------------------------


def test_empty_statement_yields_nan_not_an_error(days):
    r = merge_statement(days, pd.DataFrame(), entity_id="T", stmt_name="inc", fields=("revenue",))
    assert r.frame["revenue"].isna().all()


def test_missing_date_column_yields_nan_not_an_error(days):
    r = merge_statement(
        days, pd.DataFrame({"x": [1]}), entity_id="T", stmt_name="inc", fields=("revenue",)
    )
    assert r.frame["revenue"].isna().all()
    assert r.pit_safe is False


def test_unparseable_dates_do_not_raise(days):
    stmt = _stmt()
    stmt["filing_date"] = ["not a date", "2023-08-04"]
    r = merge_statement(days, stmt, entity_id="T", stmt_name="inc", fields=("revenue",))
    # One good row remains; no exception.
    assert r.frame["revenue"].notna().any()


def test_single_filing_is_held(days):
    """With one filing there is nothing to interpolate anyway -- it must hold."""
    r = merge_statement(days, _stmt().iloc[:1], entity_id="T", stmt_name="inc", fields=("revenue",))
    assert r.pit_safe is True
    assert r.frame["revenue"].first_valid_index() == pd.Timestamp("2023-05-05")


# --------------------------------------------------------------------------
# Multi-statement merge
# --------------------------------------------------------------------------


def test_earlier_statement_wins_a_column_name(days):
    """Priority is the caller's ordering, so which value a model sees is fixed."""
    income = _stmt(revenue=[111.0, 222.0])
    balance = pd.DataFrame(
        {
            "report_date": _stmt()["report_date"],
            "filing_date": _stmt()["filing_date"],
            "revenue": [999.0, 999.0],
        }
    )

    r = merge_statements(
        days, {"income_statement": income, "balance_sheet": balance}, entity_id="T"
    )

    assert set(r.frame["revenue"].dropna().unique()) == {111.0, 222.0}
    assert r.frame.columns.tolist() == ["revenue"]


def test_base_frame_columns_are_not_overwritten(days):
    """A value already in the base frame is kept, not replaced by a statement."""
    base = pd.DataFrame({"revenue": [7.0] * len(days)}, index=days)
    r = merge_statements(days, {"income_statement": _stmt()}, entity_id="T", base=base)

    assert set(r.frame["revenue"].unique()) == {7.0}


def test_pit_safe_result_reports_no_warnings(days):
    r = merge_statement(days, _stmt(), entity_id="T", stmt_name="inc", fields=("revenue",))
    assert summarise(r)["warnings"] == []


def test_summarise_is_json_shaped(days):
    """The run log needs plain types, not pandas objects or sets."""
    import json

    r = merge_statement(days, _stmt(), entity_id="T", stmt_name="inc", fields=("revenue",))
    payload = summarise(r)

    json.dumps(payload)  # raises if anything is not serialisable
    assert payload["leaked_days"] == 0
    assert payload["pit_safe"] is True


def test_no_warning_logged_for_the_safe_path(days, caplog):
    """A clean run must be quiet -- noise trains people to ignore the warning."""
    with caplog.at_level(logging.WARNING):
        merge_statement(days, _stmt(), entity_id="T", stmt_name="inc", fields=("revenue",))
    assert [r for r in caplog.records if "look-ahead" in r.message.lower()] == []


# --------------------------------------------------------------------------
# The shared clamp, and the W/M/Q resampler that reuses it
# --------------------------------------------------------------------------


def test_clamp_pre_public_blanking_is_measured(days):
    """The clamp returns a count, so a removal is never silent."""
    frame = pd.DataFrame({"v": [1.0] * len(days)}, index=days)
    public = pd.DatetimeIndex([pd.Timestamp("2023-05-05")])

    blanked, first_day = clamp_pre_public(frame, public)

    assert blanked == 89
    assert first_day == "2023-01-02"
    assert frame.loc[frame.index < pd.Timestamp("2023-05-05"), "v"].isna().all()


def test_clamp_pre_public_is_a_noop_when_clean(days):
    """A clean frame is left alone and reports zero."""
    frame = pd.DataFrame({"v": [1.0] * len(days)}, index=days)
    public = pd.DatetimeIndex([days[0]])

    blanked, first_day = clamp_pre_public(frame, public)

    assert (blanked, first_day) == (0, "")
    assert frame["v"].notna().all()


def test_resampler_does_not_emit_statement_values_before_filing():
    """The W/M path leaked 41 pre-filing rows; it must now emit none.

    ``build_cache_from_raw_filings`` built its target index from the price
    series lookback, which starts years before the first filing, then
    interpolated across it. Statement columns must begin at a filing date.
    """
    from operator1.features.frequency_resampler import build_cache_from_raw_filings

    inc = pd.DataFrame(
        {
            "report_date": pd.to_datetime(["2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31"]),
            "filing_date": pd.to_datetime(["2023-05-05", "2023-08-04", "2023-11-03", "2024-02-02"]),
            "revenue": [100.0] * 4,
        }
    )
    quotes = pd.DataFrame({"close": [10.0]}, index=pd.bdate_range("2022-01-03", "2024-12-31"))

    out = build_cache_from_raw_filings(
        income_df=inc,
        quotes_df=quotes,
        frequency="M",
        reference_date=pd.Timestamp("2024-12-31").date(),
    )
    cache = out.cache
    pre = cache.loc[cache.index < pd.Timestamp("2023-05-05"), "revenue"]

    assert pre.isna().all(), "statement values must not precede the first filing"
    assert cache["revenue"].first_valid_index() >= pd.Timestamp("2023-05-05")


# --------------------------------------------------------------------------
# The entry points -- the leak can be reintroduced from the CLI
# --------------------------------------------------------------------------


def _read_source(relative: str) -> str:
    from pathlib import Path

    return (Path(__file__).resolve().parents[1] / relative).read_text(encoding="utf-8")


def test_main_py_has_no_pit_mode_flag():
    """``main.py`` must not offer a mode that can select the leaky path."""
    src = _read_source("main.py")
    assert '"--pit-mode"' not in src, "main.py re-introduced a PIT mode switch"


def test_run_py_has_no_pit_mode_switch():
    """``run.py`` must not be able to override the merge policy.

    This is the bug these tests exist for: ``run.py`` hardcoded ``report_date``
    and unconditionally forwarded it, which overrode ``main.py``'s safe default
    for every interactive run.
    """
    src = _read_source("run.py")
    assert "pit_mode" not in src, "run.py re-introduced a PIT mode override"


def test_dashboard_does_not_pass_pit_mode_to_main_py():
    """The Dashboard must not forward a switch ``main.py`` no longer accepts.

    ``main.py`` removed ``--pit-mode`` when the merge became unconditionally
    point-in-time, but ``dashboard.py`` kept building
    ``["--pit-mode", "report_date"]``. ``parse_args()`` rejects unknown
    arguments with exit code 2, so **every** Dashboard "Run Analysis" failed
    before the pipeline started -- and the same command list is forwarded to
    the Kaggle kernel, so that path failed identically.

    A source check is correct here for the same reason as the two tests above:
    what matters is the argv the Dashboard builds, not a running UI.
    """
    src = _read_source("dashboard.py")
    assert '"--pit-mode"' not in src, (
        "dashboard.py sends --pit-mode, which main.py rejects (exit 2); "
        "the Dashboard cannot start any run"
    )
    assert "pit_mode" not in src, "dashboard.py re-introduced a PIT mode override"


def test_dashboard_only_passes_flags_main_py_accepts():
    """Every flag the Dashboard hands to ``main.py`` must exist in its parser.

    Guards the class of bug above rather than the single instance: a future
    rename or removal in ``main.py`` must not silently break the Dashboard.
    """
    import ast
    import re

    main_src = _read_source("main.py")
    accepted = {
        arg.value
        for node in ast.walk(ast.parse(main_src))
        if isinstance(node, ast.Call)
        and getattr(node.func, "attr", "") == "add_argument"
        for arg in node.args
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    }
    assert accepted, "could not parse any flags from main.py -- test is vacuous"

    dash_src = _read_source("dashboard.py")
    passed: set[str] = set()
    for match in re.finditer(r'sys\.executable,\s*"main\.py"(.*?)\]', dash_src, re.S):
        passed.update(re.findall(r'"(--[a-z][a-z0-9-]+)"', match.group(1)))
    passed.update(re.findall(r'cmd\.append\("(--[a-z][a-z0-9-]+)"\)', dash_src))
    assert passed, "could not find any main.py invocation in dashboard.py"

    unknown = sorted(passed - accepted)
    assert not unknown, (
        f"dashboard.py passes flags main.py rejects: {unknown} -- "
        "argparse exits 2 on these, so the Dashboard cannot start a run"
    )
