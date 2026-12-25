"""R394: hundred-and-seventieth to hundred-and-seventy-third contracts -- the four
formatting helpers of `report/report_generator.py`, plus **a real defect found and fixed**
in `_window_span_suffix`.

**170 -- `_fmt`.** The docstring is explicit that this is the second half of a fixed
leak: "Format a numeric value, or 'N/A' for None, NaN and +/-inf... a NaN used to be
rendered INTO the report as text -- measured on `_build_key_indicators_table`, a NaN
volatility printed as the cell `nan%`." Measured and pinned: `None`, `nan`, `inf` and
`-inf` all give **`"N/A"`**; a non-numeric value is returned as its own `str` (not an
exception); a real number is formatted with the requested `fmt` (default `.2f`).

**The discriminating case is the finite check.** A body that let `f"{float(nan):.2f}"`
through returns the string **`'nan'`** -- the exact leak the docstring names.

**171 -- `_pct`.** "Format as a percentage string, with the same NaN/inf rule as
`_fmt`." Measured and pinned: `None`/`nan`/`inf` give `"N/A"`, a non-numeric returns its
own `str`, and a number is **multiplied by 100 and rendered to one decimal with a
trailing `%`** (`0.1234 -> '12.3%'`, `1.0 -> '100.0%'`, `-0.5 -> '-50.0%'`).

**The discriminating case is the scaling.** A body returning `f"{f:.1f}%"` gives
`0.1%` where `10.0%` was meant -- the right shape, a factor of 100 wrong.

**172 -- `_humanize_var`.** "Convert a snake_case variable name to a human-readable
label." Measured and pinned: a name in `_VARIABLE_DISPLAY_NAMES` returns **the table
entry verbatim**, anything else has underscores replaced with spaces, the five
dimension suffixes are rewritten as a parenthesised tag (`some_weird_21d ->
'Some Weird (21D)'`), and the result is title-cased. **The discriminating case is the
table lookup.** A body that skipped it would still produce a plausible title-cased
label for `free_cash_flow` -- `'Free Cash Flow'` is the table's answer, so the pin is
the *use* of the table, checked with a name whose table entry differs from the generic
transform.

**173 -- `_window_span_suffix`.** The docstring states the rule and the reason: "Ledger
R190: this line hardcoded '(approximately 2 years)'. Measured, a `--years 5` run
covering 2020-01-01..2026-12-31 was still described as 'approximately 2 years'... The
span is now computed from the same dates printed beside it, and an unparseable or
absent range yields no claim at all rather than a default." Measured and pinned: an
absent, unparseable or non-positive span returns the **empty string** (no claim);
a span under a year is reported in months; a longer one as `(approximately N.N years)`
computed from the same dates (the 5-year window really gives `7.0 years`); and only
the first 10 characters of a timestamp are parsed.

**A REAL DEFECT FOUND AND FIXED HERE (R394).** `months = round(days / 30.44)` with no
floor printed **`" (0 months)"`** for any window of 1..15 days (measured on
`2020-01-01..2020-01-02`), which is the same class as the hardcoded "2 years" R190 was
written to remove: the LIMITATIONS section stated something false about the window, on
the one line a reader consults to know what was analysed. The fix returns
`" (N day(s))"` when `months < 1`; verified across 1d/5d/15d/1mo/6mo/1yr+/5yr.

**The discriminating case is the "no claim" branch.** A body defaulting to a fixed
phrase returns a non-empty string for a missing or reversed range -- precisely the
behaviour R190 replaced.

NOT pinned here: the ~60 `_build_*` section builders and `ReportTier`.
"""

from __future__ import annotations

import math

from operator1.contracts import Contract, ContractViolation
from operator1.report.report_generator import (
    _VARIABLE_DISPLAY_NAMES,
    _fmt,
    _humanize_var,
    _pct,
    _window_span_suffix,
)

# ---------------------------------------------------------------- 170


def _ensures_fmt(args, _kwargs, result) -> bool:
    val = args[0]
    fmt = args[1] if len(args) > 1 else ".2f"
    if not isinstance(result, str):
        return False
    # THE RULE: None, NaN and +/-inf are the N/A sentinel -- never the word "nan"
    if val is None:
        return result == "N/A"
    try:
        f = float(val)
    except (TypeError, ValueError):
        # THE RULE: a non-numeric value is returned as its own string
        return result == str(val)
    if not math.isfinite(f):
        return result == "N/A"
    return result == f"{f:{fmt}}"


_FMT_CASES = (
    (None,),
    (float("nan"),),
    (float("inf"),),
    (float("-inf"),),
    (3.14159,),
    (3.14159, ".0f"),
    ("abc",),
)

FMT_CONTRACT = Contract(name="_fmt", requires=None, ensures=_ensures_fmt, cases=_FMT_CASES)


# ---------------------------------------------------------------- 171


def _ensures_pct(args, _kwargs, result) -> bool:
    val = args[0]
    if not isinstance(result, str):
        return False
    if val is None:
        return result == "N/A"
    try:
        f = float(val)
    except (TypeError, ValueError):
        return result == str(val)
    if not math.isfinite(f):
        return result == "N/A"
    # THE RULE: scaled by 100, one decimal, trailing percent sign
    return result == f"{f * 100:.1f}%"


_PCT_CASES = (
    (None,),
    (float("nan"),),
    (float("inf"),),
    (0.1234,),
    (1.0,),
    (-0.5,),
    ("abc",),
)

PCT_CONTRACT = Contract(name="_pct", requires=None, ensures=_ensures_pct, cases=_PCT_CASES)


# ---------------------------------------------------------------- 172

_HUMANIZE_CASES = (
    ("free_cash_flow",),
    ("return_1d",),
    ("some_weird_21d",),
    ("unknown_thing",),
    ("",),
)


def _ensures_humanize(args, _kwargs, result) -> bool:
    (name,) = args
    if not isinstance(result, str):
        return False
    # THE RULE: the display-name table wins, verbatim
    if name in _VARIABLE_DISPLAY_NAMES:
        return result == _VARIABLE_DISPLAY_NAMES[name]
    human = name.replace("_", " ").replace("  ", " ").strip()
    for suffix in ("1d", "5d", "21d", "63d", "252d"):
        if human.endswith(f" {suffix}"):
            human = human[: -len(suffix) - 1] + f" ({suffix})"
    # THE RULE: otherwise underscores become spaces, suffixes become a tag, title case
    return result == human.title()


HUMANIZE_CONTRACT = Contract(
    name="_humanize_var", requires=None, ensures=_ensures_humanize, cases=_HUMANIZE_CASES
)


# ---------------------------------------------------------------- 173

_SPAN_CASES = (
    ({},),
    ({"start": None, "end": "2020-01-01"},),
    ({"start": "garbage", "end": "2020-01-01"},),
    ({"start": "2020-01-01", "end": "2020-01-01"},),
    ({"start": "2020-01-01", "end": "2019-01-01"},),
    ({"start": "2020-01-01", "end": "2020-01-06"},),
    ({"start": "2020-01-01", "end": "2020-02-01"},),
    ({"start": "2020-01-01", "end": "2020-07-01"},),
    ({"start": "2020-01-01", "end": "2026-12-31"},),
    ({"start": "2020-01-01T10:00:00", "end": "2022-01-01T10:00:00"},),
)


def _ensures_span(args, _kwargs, result) -> bool:
    (date_range,) = args
    if not isinstance(result, str):
        return False
    start, end = date_range.get("start"), date_range.get("end")
    # THE RULE: an absent, unparseable or non-positive range makes NO claim
    if not start or not end:
        return result == ""
    try:
        from datetime import date as _date

        parsed_start = _date.fromisoformat(str(start)[:10])
        parsed_end = _date.fromisoformat(str(end)[:10])
    except (TypeError, ValueError):
        return result == ""
    days = (parsed_end - parsed_start).days
    if days <= 0:
        return result == ""
    # THE RULE: a sub-half-month window is stated in DAYS, not "0 months" (R394)
    if days / 365.25 < 1.0:
        months = round(days / 30.44)
        if months < 1:
            return result == f" ({days} day{'s' if days != 1 else ''})"
        return result == f" ({months} month{'s' if months != 1 else ''})"
    return result == f" (approximately {days / 365.25:.1f} years)"


SPAN_CONTRACT = Contract(
    name="_window_span_suffix", requires=None, ensures=_ensures_span, cases=_SPAN_CASES
)


def test_the_four_formatter_contracts_hold():
    assert FMT_CONTRACT.check(_fmt) == len(_FMT_CASES)
    assert PCT_CONTRACT.check(_pct) == len(_PCT_CASES)
    assert HUMANIZE_CONTRACT.check(_humanize_var) == len(_HUMANIZE_CASES)
    assert SPAN_CONTRACT.check(_window_span_suffix) == len(_SPAN_CASES)


def test_a_nan_never_reaches_a_report_cell_as_the_word_nan():
    """The discriminating rule: the R189 leak had a NaN printed as `nan%`."""
    for bad in (None, float("nan"), float("inf"), float("-inf")):
        assert _fmt(bad) == "N/A", bad
        assert _pct(bad) == "N/A", bad
    assert _fmt("abc") == "abc"
    assert _fmt(3.14159) == "3.14"
    assert _fmt(3.14159, ".0f") == "3"
    assert _pct(0.1234) == "12.3%"
    assert _pct(1.0) == "100.0%"
    assert _pct(-0.5) == "-50.0%"


def _as_finite(val) -> float | str:
    """The shared guard both formatters duplicate in production: None and non-numeric
    and non-finite all resolve before the format string. Written once here so the two
    falsification bodies below stay shorter than the duplicate-code window."""
    if val is None:
        return "N/A"
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    return f if math.isfinite(f) else "N/A"


def test_the_pct_contract_refuses_an_unscaled_body():
    def unscaled(val) -> str:
        """The broken shape: the percent sign without the factor of 100."""
        guarded = _as_finite(val)
        if isinstance(guarded, str):
            return guarded
        return f"{guarded:.1f}%"

    assert unscaled(0.1234) == "0.1%", "the right shape, a factor of 100 wrong"
    try:
        PCT_CONTRACT.check(unscaled)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unscaled body.
        pass
    else:
        raise AssertionError("the clause accepted an unscaled percentage")


def test_the_humanize_contract_refuses_a_body_that_skips_the_table():
    def no_table(name: str) -> str:
        """The broken shape: the display-name table ignored."""
        human = name.replace("_", " ").strip()
        for suffix in ("1d", "5d", "21d", "63d", "252d"):
            if human.endswith(f" {suffix}"):
                human = human[: -len(suffix) - 1] + f" ({suffix})"
        return human.title()

    # the table entry for free_cash_flow is the pinned label, not the generic transform
    assert no_table("free_cash_flow") == "Free Cash Flow"
    assert _humanize_var("free_cash_flow") == _VARIABLE_DISPLAY_NAMES["free_cash_flow"]
    assert _humanize_var("some_weird_21d") == "Some Weird (21D)"
    assert _humanize_var("") == ""
    try:
        HUMANIZE_CONTRACT.check(no_table)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the table-less body (any name whose
        # table entry differs from the generic transform exposes it).
        pass
    else:
        raise AssertionError("the clause accepted a body that skips the display table")


def test_the_window_span_suffix_says_nothing_when_it_cannot_measure():
    """The discriminating rule: R190's hardcoded phrase must not come back."""
    assert _window_span_suffix({}) == ""
    assert _window_span_suffix({"start": None, "end": "2020-01-01"}) == ""
    assert _window_span_suffix({"start": "garbage", "end": "2020-01-01"}) == ""
    assert _window_span_suffix({"start": "2020-01-01", "end": "2020-01-01"}) == ""
    assert _window_span_suffix({"start": "2020-01-01", "end": "2019-01-01"}) == ""


def test_a_short_window_is_stated_in_days_not_zero_months():
    """R394 -- the real defect: 1..15 days printed `(0 months)`."""
    assert _window_span_suffix({"start": "2020-01-01", "end": "2020-01-02"}) == " (1 day)"
    assert _window_span_suffix({"start": "2020-01-01", "end": "2020-01-06"}) == " (5 days)"
    assert _window_span_suffix({"start": "2020-01-01", "end": "2020-01-16"}) == " (15 days)"
    assert _window_span_suffix({"start": "2020-01-01", "end": "2020-02-01"}) == " (1 month)"
    assert _window_span_suffix({"start": "2020-01-01", "end": "2020-07-01"}) == " (6 months)"
    assert _window_span_suffix({"start": "2020-01-01", "end": "2026-12-31"}) == (
        " (approximately 7.0 years)"
    )
    # the exact boundary sweep: no day-count in the first year may start "(0 "
    from datetime import date, timedelta

    start = date(2020, 1, 1)
    for offset in range(1, 365):
        end = start + timedelta(days=offset)
        suffix = _window_span_suffix({"start": start.isoformat(), "end": end.isoformat()})
        assert not suffix.startswith(" (0 "), (offset, suffix)
        assert suffix != ""


def test_the_span_contract_refuses_the_zero_month_body():
    def zero_months(date_range) -> str:
        """The pre-R394 body: round() with no floor, so 5 days prints `(0 months)`."""
        start, end = date_range.get("start"), date_range.get("end")
        if not start or not end:
            return ""
        from datetime import date as _date

        try:
            parsed_start = _date.fromisoformat(str(start)[:10])
            parsed_end = _date.fromisoformat(str(end)[:10])
        except (TypeError, ValueError):
            return ""
        days = (parsed_end - parsed_start).days
        if days <= 0:
            return ""
        if days / 365.25 < 1.0:
            return f" ({round(days / 30.44)} month{'s' if round(days / 30.44) != 1 else ''})"
        return f" (approximately {days / 365.25:.1f} years)"

    assert zero_months({"start": "2020-01-01", "end": "2020-01-06"}) == " (0 months)"
    try:
        SPAN_CONTRACT.check(zero_months)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the `(0 months)` render.
        pass
    else:
        raise AssertionError("the clause accepted the zero-month body")
