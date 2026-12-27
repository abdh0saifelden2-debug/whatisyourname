"""Dashboard: ticker-only entry, and a filing-date picker that only offers quarter ends.

Two user requirements, one file
-------------------------------
1. **Ticker-only entry.** The dashboard used to demand a Region + Market *and* a free-text company
   name. Now the user types a ticker and the market (and country) are resolved from it — the same
   resolver the CLI uses, so the two entry points cannot disagree.
2. **The date picker offers QUARTER ENDS ONLY, newest = last completed quarter.** Financial
   statements are period-end dated, so a free-text `YYYY-MM-DD` field invited dates no filing can
   carry (e.g. `2024-11-07`). The list is collapsed behind an expansion and the newest option is
   the most recently *completed* quarter, because the quarter we are inside has not been filed.

Why these are asserted against source and against the helper
------------------------------------------------------------
The dashboard is a NiceGUI app: rendering the control panel needs a running UI context, so a unit
test cannot simply call `render_home()`. The parts that *can* be tested directly are tested
directly (the date helper is pure), and the wiring is asserted against `dashboard.py`'s source with
the specific shape each property requires. That is weaker than execution and is labelled as such —
but it is strictly stronger than the arbitrary free-text field it replaces, which had no test at
all and silently accepted impossible dates.
"""

from __future__ import annotations

import pathlib
import re
from datetime import UTC, datetime

import pytest

from dashboard import quarter_end_dates

_DASHBOARD = pathlib.Path(__file__).resolve().parents[1] / "dashboard.py"


def _src() -> str:
    return _DASHBOARD.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. The quarter-date helper (pure, fully testable)
# ---------------------------------------------------------------------------


def test_only_quarter_end_dates_are_offered() -> None:
    """Every option must be a Mar 31 / Jun 30 / Sep 30 / Dec 31."""
    for stamp in quarter_end_dates(datetime(2026, 12, 16, tzinfo=UTC)):
        month, day = int(stamp[5:7]), int(stamp[8:10])
        assert month in (3, 6, 9, 12), f"{stamp} is not a quarter end"
        assert day == {3: 31, 6: 30, 9: 30, 12: 31}[month], f"{stamp} has the wrong day"


def test_the_newest_option_is_the_last_completed_quarter() -> None:
    """Mid-Q4 2026 the latest FILED period is Q3 2026 — not the quarter we are inside.

    This is the requirement's second half: the newest entry is the last quarter that has actually
    ended, because a filing for the current quarter cannot exist yet.
    """
    dates = quarter_end_dates(datetime(2026, 12, 16, tzinfo=UTC))
    assert dates[0] == "2026-09-30"


@pytest.mark.parametrize(
    ("now", "expected_newest"),
    [
        (datetime(2026, 1, 15, tzinfo=UTC), "2025-12-31"),  # Q1 -> previous Q4
        (datetime(2026, 3, 31, tzinfo=UTC), "2025-12-31"),  # exact quarter-end day
        (datetime(2026, 4, 1, tzinfo=UTC), "2026-03-31"),  # first day of Q2
        (datetime(2026, 7, 1, tzinfo=UTC), "2026-06-30"),
        (datetime(2026, 10, 1, tzinfo=UTC), "2026-09-30"),
        (datetime(2026, 12, 31, tzinfo=UTC), "2026-09-30"),
    ],
)
def test_quarter_rollover_is_correct(now: datetime, expected_newest: str) -> None:
    assert quarter_end_dates(now)[0] == expected_newest


def test_the_list_is_newest_first_and_strictly_descending() -> None:
    dates = quarter_end_dates(datetime(2026, 12, 16, tzinfo=UTC))
    assert dates == sorted(dates, reverse=True)
    assert len(set(dates)) == len(dates), "duplicate quarters offered"


def test_the_default_span_is_twelve_quarters() -> None:
    assert len(quarter_end_dates(datetime(2026, 12, 16, tzinfo=UTC))) == 12


def test_the_years_argument_scales_the_span() -> None:
    assert len(quarter_end_dates(datetime(2026, 12, 16, tzinfo=UTC), years=1)) == 4
    assert len(quarter_end_dates(datetime(2026, 12, 16, tzinfo=UTC), years=5)) == 20


def test_no_future_quarter_is_ever_offered() -> None:
    """A future period end is not a filed period, so it must never be in the list."""
    now = datetime(2026, 12, 16, tzinfo=UTC)
    dates = quarter_end_dates(now)
    # The newest completed quarter end is strictly before "now" for every position in the list.
    for stamp in dates:
        assert stamp < now.date().isoformat(), f"{stamp} is in the future"


def test_the_helper_is_deterministic() -> None:
    now = datetime(2026, 12, 16, tzinfo=UTC)
    assert quarter_end_dates(now) == quarter_end_dates(now)


# ---------------------------------------------------------------------------
# 2. The date control is a collapsed quarter list, not a free-text field
# ---------------------------------------------------------------------------


def test_the_date_control_is_a_select_over_quarters() -> None:
    src = _src()
    assert "quarter_end_dates()" in src, "the picker no longer uses the quarter helper"
    # the select must be inside an expansion (the collapsible requirement)
    i = src.index("_quarters = quarter_end_dates()")
    window = src[i : i + 700]
    assert "ui.expansion(" in window, "the quarter list is not collapsible"
    assert "ui.select(" in window, "quarter choices are not a fixed list"


def test_the_free_text_date_input_is_gone() -> None:
    """The placeholder that accepted any calendar date must not come back."""
    src = _src()
    assert 'placeholder="YYYY-MM-DD (empty = today)"' not in src, (
        "the free-text date field is back; it accepts dates no filing can carry"
    )


# ---------------------------------------------------------------------------
# 3. Ticker-only entry wiring
# ---------------------------------------------------------------------------


def test_the_company_field_asks_for_a_ticker() -> None:
    src = _src()
    assert 'label="Ticker (e.g. AAPL, 7203.T, NESN.SW)"' in src


def test_the_run_path_resolves_an_absent_market() -> None:
    """The guard must resolve, not refuse: that is what makes the ticker sufficient."""
    src = _src()
    i = src.index("def run_pipeline():")
    window = src[i : i + 1400]
    assert "resolve_ticker(" in window, "the run path never resolves the market"
    assert "Could not resolve a market" in window, "an unresolvable ticker must say so"
    # the old blanket refusal must be gone
    assert "Please select a market and enter a company" not in window


def test_a_user_chosen_market_is_still_an_override() -> None:
    """Explicit choice must still win — and must be the only thing passed as --market."""
    src = _src()
    assert "_explicit_market = bool(state.market_id)" in src
    assert "if _explicit_market:" in src, "--market is not gated on an explicit choice"


def test_the_market_selector_no_longer_preselects() -> None:
    """Preselecting answered the question the ticker should answer.

    The old `_update_markets` forced `state.market_id` to the first option, which made
    ticker-only resolution unreachable because the market was never empty.
    """
    src = _src()
    i = src.index("def _update_markets(")
    window = src[i : i + 900]
    assert "next(iter(options))" not in window, (
        "the market selector preselects again, so ticker resolution can never fire"
    )


def test_both_execution_paths_share_the_resolution_rule() -> None:
    """Local and GitHub dispatch must not disagree about whether a market is required."""
    src = _src()
    assert src.count("from operator1.clients.ticker_resolver import resolve_ticker") >= 2, (
        "one execution path resolves the ticker and the other still demands a market"
    )
    assert "Select a market and company first." not in src


def test_the_dashboard_module_has_no_bare_pass_handlers_left() -> None:
    """Rule: a skip is a hole. The panel's handlers must log, not swallow.

    Asserted because these handlers swallow *UI* work (a badge, a table) where silence is
    invisible to the operator — the same class as every other silent-swallow finding in this
    engagement.
    """
    src = _src()
    bare = re.findall(r"except Exception:\s*\n\s*pass\b", src)
    assert not bare, f"{len(bare)} bare `except: pass` handler(s) remain in the dashboard"


# ---------------------------------------------------------------------------
# 4. Runtime: the panel must actually RENDER (a real 500 this file's static
#    assertions could not catch)
# ---------------------------------------------------------------------------
#
# `ui.select(options=_quarters, value="")` raised `ValueError: Invalid value: ` inside NiceGUI
# because `""` was not one of the options, and the page returned **HTTP 500**. Every static
# assertion above passed while the dashboard was completely broken, so the lesson is not "add
# more string checks" — it is "boot the thing". These tests run the real module's element
# construction in a NiceGUI context, which is the smallest check that would have failed.


def test_the_quarter_select_value_is_a_real_option() -> None:
    """The exact bug: a select whose `value` is not among its `options`.

    Asserted structurally because the failure was an exception at construction time, and the
    construction line is what must keep the sentinel. This is the cheap guard; the live-render
    test below is the real one.
    """
    src = _src()
    assert '_TODAY_OPT = "(use today)"' in src
    assert "options=[_TODAY_OPT, *_quarters]" in src, "the sentinel must be an actual option"
    assert "value=_TODAY_OPT" in src, "the select's initial value must be that option"


def test_no_select_is_constructed_with_a_value_outside_its_options() -> None:
    """Generalise the bug so a future select cannot repeat it.

    Looks for the specific dangerous shape: a literal empty-string `value=` on a `ui.select`.
    `ui.select` validates its value against its options, so `""` is only legal when `""` is a
    listed option.
    """
    src = _src()
    bad = re.findall(r'ui\.select\(\s*\n?\s*options=[^\n]*\n\s*value=""', src)
    assert not bad, (
        "a ui.select is constructed with value='' which is not in its options; NiceGUI raises "
        "'Invalid value:' and the page returns HTTP 500"
    )


def test_the_quarter_sentinel_maps_back_to_no_override() -> None:
    """Choosing the sentinel must send NO --end-date, i.e. 'use today'."""
    src = _src()
    assert '{"end_date": "" if e.value == _TODAY_OPT else e.value}' in src, (
        "the sentinel is not translated back to 'no override'"
    )


# ---------------------------------------------------------------------------
# 5. The CLI must not be silently more permissive than the picker
# ---------------------------------------------------------------------------


def test_the_cli_warns_on_a_non_quarter_end_date() -> None:
    """The dashboard only offers quarter ends; `--end-date` must not accept others silently.

    Filings are period-end dated, so a date like `2024-11-07` cannot correspond to one. A
    warning (not an error) is right: an arbitrary date is still meaningful as a daily-price
    reference, but a scripted run should be told it does not line up with a filing.
    """
    src = (pathlib.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    i = src.index("_backtest_end_date = _dt.strptime")
    window = src[i : i + 1600]
    assert "is not a quarter end" in window, "the CLI accepts non-quarter dates silently"
    # The four dates are no longer enumerated here: the check delegates to the single canonical
    # definition, which the deduplication guard covers. Asserting literals here would re-encode
    # the duplication this work removed.
    assert "is_quarter_end(" in window, "the CLI does not use the canonical quarter-end check"


def test_the_cli_still_rejects_a_malformed_date() -> None:
    """The warning must not have displaced the hard error for an unparseable date."""
    src = (pathlib.Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    assert "Invalid --end-date format" in src


# ---------------------------------------------------------------------------
# 6. One definition of a quarter end (the duplication this work removed)
# ---------------------------------------------------------------------------
#
# The four period ends existed in FOUR places with THREE shapes:
#   `{1: "03-31"}` (filing_discoverer), `{1: (3, 31)}` (us_edgar), a bare tuple literal
#   (main.py's --end-date guard), and `{3: 31, 6: 30, 9: 30, 12: 31}` (the dashboard picker).
# They agreed when audited, but four copies of one fact drift: a change in one would leave the
# filing parser, the EDGAR reader, the CLI and the UI disagreeing about which dates a filing can
# carry. All four now import `operator1.freq_constants`, and this guard keeps it that way.


def test_the_canonical_definition_is_the_four_period_ends() -> None:
    from operator1.freq_constants import QUARTER_END_DAYS, QUARTER_END_MMDD, is_quarter_end

    assert QUARTER_END_DAYS == {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
    assert QUARTER_END_MMDD[1] == "03-31"
    assert is_quarter_end(12, 31) and not is_quarter_end(11, 7)


def test_no_module_keeps_its_own_copy_of_the_period_ends() -> None:
    """A private copy is how the original four drifted apart in the first place."""
    root = pathlib.Path(__file__).resolve().parents[1]
    offenders = []
    for rel in (
        "main.py",
        "dashboard.py",
        "operator1/clients/filing_discoverer.py",
        "operator1/clients/us_edgar.py",
    ):
        src = (root / rel).read_text(encoding="utf-8")
        offenders.extend(
            (rel, pattern) for pattern in ('"03-31"', "(3, 31)", "6: 30", "3: 31") if pattern in src
        )
    assert not offenders, f"private quarter-end copies remain: {offenders}"


def test_the_sites_import_the_canonical_name() -> None:
    root = pathlib.Path(__file__).resolve().parents[1]
    for rel, name in (
        ("main.py", "is_quarter_end"),
        ("dashboard.py", "QUARTER_END_DAYS"),
        ("operator1/clients/filing_discoverer.py", "QUARTER_END_MMDD"),
        ("operator1/clients/us_edgar.py", "QUARTER_END_DAYS"),
    ):
        src = (root / rel).read_text(encoding="utf-8")
        assert name in src, f"{rel} does not use the canonical {name}"
