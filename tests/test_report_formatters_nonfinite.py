"""NaN and inf were rendered INTO the report as the words "nan" / "nan%" (R189).

`_fmt` and `_pct` in `operator1/report/report_generator.py` are used at **123 call
sites** -- every numeric cell in the fallback report goes through them. Both checked only
`val is None`, so a non-finite float fell through to `f"{float(val):.2f}"`, which is the
literal string ``'nan'``.

Measured on the real builder, before the fix:

    | Volatility (21d) | nan% |

A reader cannot tell that from a measurement, which is the same "silence reads as data"
class as F09. The profile side was already protected: `operator1/json_safe.safe_float`
maps NaN/inf to ``None`` when a value is written INTO `company_profile.json` (verified:
the committed profile contains **0** non-finite numbers). This closes the other end --
values computed *inside* the report (a mean of an empty slice, a ratio with a zero
denominator) never reach a cell as text.

The missing-value convention in this module is ``N/A`` (19 existing uses), so that is
what non-finite values now produce.
"""

from __future__ import annotations

import math

import pytest

from operator1.report.report_generator import _build_key_indicators_table, _fmt, _pct


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_the_formatters_never_emit_a_non_finite_token(bad: float) -> None:
    """The defect: `f"{float(nan):.2f}"` is the string 'nan'."""
    assert _fmt(bad) == "N/A", f"_fmt({bad}) still renders a non-finite token"
    assert _pct(bad) == "N/A", f"_pct({bad}) still renders a non-finite token"


def test_the_formatters_never_produce_the_words_nan_or_inf() -> None:
    """Property form: whatever the input, the output contains no 'nan'/'inf' token."""
    for bad in (float("nan"), float("inf"), float("-inf")):
        for out in (_fmt(bad), _pct(bad)):
            assert "nan" not in out.lower()
            assert "inf" not in out.lower()


def test_ordinary_values_are_unchanged() -> None:
    """The guard must not alter finite formatting (123 call sites depend on it)."""
    assert _fmt(1.234) == "1.23"
    assert _fmt(1.234, ".1f") == "1.2"
    assert _pct(0.1234) == "12.3%"
    assert _pct(-0.5) == "-50.0%"


def test_none_still_renders_as_na() -> None:
    assert _fmt(None) == "N/A"
    assert _pct(None) == "N/A"


def test_a_non_numeric_string_is_passed_through() -> None:
    """Unchanged behaviour: a non-numeric value is shown as-is, not swallowed."""
    assert _fmt("abc") == "abc"
    assert _pct("abc") == "abc"


def test_the_indicators_table_shows_na_not_nan() -> None:
    """The end-to-end path that exposed it."""
    profile = {
        "current_state": {
            "tier3_stability": {"volatility_21d": float("nan"), "drawdown_252d": -0.75}
        },
        "financial_health": {},
    }
    out = _build_key_indicators_table(profile)
    assert "nan%" not in out.lower()
    assert "| Volatility (21d) | N/A |" in out
    # A finite neighbour is untouched.
    assert "-75.0%" in out


def test_the_committed_profile_carries_no_non_finite_numbers() -> None:
    """The other end of the same rule, so this pair cannot regress silently.

    `safe_float` is what keeps NaN out of the profile; if that ever stops holding, the
    report would receive NaN through `profile.get(...)` rather than computing it.
    """
    import json
    import pathlib

    path = pathlib.Path(__file__).resolve().parents[1] / "cache" / "company_profile.json"
    if not path.exists():
        pytest.skip("no committed profile in this workspace (cache/ is git-ignored)")

    data = json.loads(path.read_text(encoding="utf-8"))

    def walk(obj):
        if isinstance(obj, dict):
            for value in obj.values():
                yield from walk(value)
        elif isinstance(obj, list):
            for value in obj:
                yield from walk(value)
        else:
            yield obj

    bad = [v for v in walk(data) if isinstance(v, float) and not math.isfinite(v)]
    assert not bad, f"the profile carries non-finite numbers: {bad[:5]}"


# ---------------------------------------------------------------------------
# R190: LIMITATIONS hardcoded "(approximately 2 years)"
# ---------------------------------------------------------------------------


def _limitations(start, end):
    from operator1.report.report_generator import _build_limitations

    return _build_limitations(
        {
            "meta": {"date_range": {"start": start, "end": end}},
            "data_quality": {},
            "failed_modules": [],
            "estimation": {},
        }
    )


def test_the_limitations_window_reports_the_real_span():
    """A 7-year run was described as "approximately 2 years" (the hardcoded claim)."""
    text = _limitations("2020-01-01", "2026-12-31")
    assert "approximately 7.0 years" in text, text
    assert "approximately 2 years" not in text, "the hardcoded 2-year claim is back"


def test_a_two_year_window_still_reads_as_two_years():
    assert "approximately 2.0 years" in _limitations("2024-12-06", "2026-12-06")


def test_a_sub_year_window_is_reported_in_months():
    """A 7-month window must not be rounded up into a year claim."""
    text = _limitations("2026-06-01", "2026-12-31")
    assert "months" in text
    assert "years" not in text


def test_an_absent_window_makes_no_claim():
    """No dates: print N/A and say nothing about a length."""
    text = _limitations(None, None)
    assert "N/A" in text
    assert "years" not in text
    assert "months" not in text


# ---------------------------------------------------------------------------
# R191: Data Missingness read a key nothing writes
# ---------------------------------------------------------------------------


def _limitations_with_quality(data_quality):
    from operator1.report.report_generator import _build_limitations

    return _build_limitations(
        {
            "meta": {"date_range": {"start": "2024-12-06", "end": "2026-12-06"}},
            "data_quality": data_quality,
            "failed_modules": [],
            "estimation": {},
        }
    )


def test_the_missingness_block_reads_the_real_coverage_key():
    """The producer writes `target.coverage_per_variable` (fractions), not `variable_coverage`."""
    text = _limitations_with_quality(
        {
            "available": True,
            "target": {
                "coverage_per_variable": {"close": 0.998, "accruals": 0.0, "volatility_21d": 0.5},
                "overall_coverage_pct": 42.7,
            },
        }
    )
    assert "Variable-level coverage data not available" not in text, (
        "the block fell through to the empty branch -- the key it reads is not the one written"
    )
    assert "**2** variable(s) have less than 80% coverage" in text, text
    assert "accruals: 0.0%" in text
    assert "volatility_21d: 50.0%" in text
    # the close series is 99.8% covered, so it is NOT in the low-coverage list
    assert "close: 99.8%" not in text
    assert "Overall variable coverage: 42.7%" in text


def test_a_fully_covered_profile_says_so():
    text = _limitations_with_quality(
        {"available": True, "target": {"coverage_per_variable": {"close": 1.0, "volume": 0.95}}}
    )
    assert "All variables have 80%+ coverage." in text


def test_no_coverage_data_still_reports_that_honestly():
    text = _limitations_with_quality({"available": True, "target": {}})
    assert "Variable-level coverage data not available." in text


def test_no_quality_report_at_all_says_so():
    text = _limitations_with_quality({"available": False})
    assert "Data quality report not generated; coverage unknown." in text
