"""R473: two-hundred-and-sixty-fifth contract -- `operator1.features.
filing_calendar.detect_filing_frequency` and `predict_next_filing_date`.

`detect_filing_frequency(filing_dates)`: fewer than 2 dates -> **"unknown"**;
else the median gap between sorted dates decides -- `< 120` -> **quarterly**,
`< 250` -> semiannual, `< 500` -> annual, else **unknown**.

`predict_next_filing_date(result, reference_date)`: the period map is quarterly
**63**, semi-annual 126, annual 252 trading days and **90** for an unknown
frequency; `calendar_days = int(period * 1.4)`; the next date is
`latest + calendar_days`, **advanced by whole periods while it is still before
`reference_date`**; `days_until` is the remaining days; the confidence ladder is
**0.9** when `coverage_ratio >= 0.9`, **0.8** when `>= 0.7`, **0.5** when `< 0.5`,
else **0.7**; with no filing dates (and no age + reference) the result is
`{"available": False, "error": "no filing dates available for prediction"}`.

Measured and pinned:

* quarterly / semiannual / annual / unknown frequencies on dated lists, plus
  `<2` dates and an empty list -> unknown;
* quarterly with latest 2024-06-30 vs reference 2024-07-01 -> **2024-09-26**,
  days_until **87**, confidence **0.9** (coverage 0.95);
* coverage 0.75 -> next **2024-09-23**, days 84, confidence **0.8**;
* annual coverage 0.4 -> next **2025-03-18**, days **260**, confidence **0.5**;
* an unknown frequency -> 90*1.4 = 126 -> **2024-08-03**, days 33;
* no filing dates -> unavailable with the error string.

**Discriminating cases:** the three gap thresholds, the 1.4x calendar conversion
(126 for quarterly) and the confidence ladder boundaries.

NOT pinned here: `analyze_filing_calendar`, `inject_filing_freshness`.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features.filing_calendar import (
    FilingCalendarResult,
    detect_filing_frequency,
    predict_next_filing_date,
)

_REF = pd.Timestamp("2024-07-01")


def _T(s: str) -> pd.Timestamp:
    return pd.Timestamp(s)


_FREQ_QUARTERLY = [_T("2020-03-31"), _T("2020-06-30"), _T("2020-09-30")]
_FREQ_SEMI = [_T("2020-06-30"), _T("2020-12-31"), _T("2021-06-30")]
_FREQ_ANNUAL = [_T("2020-12-31"), _T("2021-12-31"), _T("2022-12-31")]
_FREQ_LONG = [_T("2018-01-01"), _T("2022-01-01")]
_FREQ_ONE = [_T("2020-12-31")]
# Median gap 110 days: quarterly under the real "< 120" threshold, but a body
# using "< 100" would return "semiannual".
_FREQ_GAP110 = [_T("2020-01-01"), _T("2020-04-20"), _T("2020-08-08")]

_FREQ_CONTRACT = Contract(
    name="detect_filing_frequency",
    requires=None,
    ensures=lambda args, _kwargs, result: (
        result == ("unknown" if not args[0] else _FREQ_EXPECTED[id(args[0])])
    ),
    cases=tuple(
        (d,)
        for d in (
            _FREQ_QUARTERLY,
            _FREQ_SEMI,
            _FREQ_ANNUAL,
            _FREQ_LONG,
            _FREQ_ONE,
            _FREQ_GAP110,
            [],
        )
    ),
)
_FREQ_EXPECTED = {
    id(_FREQ_QUARTERLY): "quarterly",
    id(_FREQ_SEMI): "semiannual",
    id(_FREQ_ANNUAL): "annual",
    id(_FREQ_LONG): "unknown",
    id(_FREQ_ONE): "unknown",
    id(_FREQ_GAP110): "quarterly",
}

_R_Q = FilingCalendarResult(
    detected_frequency="quarterly", filing_dates=["2024-03-31", "2024-06-30"], coverage_ratio=0.95
)
_R_Q75 = FilingCalendarResult(
    detected_frequency="quarterly", filing_dates=["2024-03-31"], coverage_ratio=0.75
)
_R_A40 = FilingCalendarResult(
    detected_frequency="annual", filing_dates=["2024-03-31"], coverage_ratio=0.4
)
_R_WEIRD = FilingCalendarResult(
    detected_frequency="weird", filing_dates=["2024-03-31"], coverage_ratio=0.8
)
_R_NODATE = FilingCalendarResult(detected_frequency="quarterly", filing_dates=[])

_NEXT_EXPECTED = {
    id(_R_Q): ("2024-09-26", 87, 0.9),
    id(_R_Q75): ("2024-09-23", 84, 0.8),
    id(_R_A40): ("2025-03-18", 260, 0.5),
    id(_R_WEIRD): ("2024-08-03", 33, 0.8),
}

_NEXT_CONTRACT = Contract(
    name="predict_next_filing_date",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(args[0], result),
    cases=(
        (_R_Q, _REF),
        (_R_Q75, _REF),
        (_R_A40, _REF),
        (_R_WEIRD, _REF),
        (_R_NODATE, _REF),
    ),
)


def _matches(result_obj, out) -> bool:
    if result_obj is _R_NODATE:
        return out.get("available") is False and "no filing dates" in out.get("error", "")
    exp = _NEXT_EXPECTED[id(result_obj)]
    return (
        out.get("available") is True
        and out["next_expected_date"] == exp[0]
        and out["days_until"] == exp[1]
        and abs(out["confidence"] - exp[2]) < 1e-9
        and out["frequency_basis"] == result_obj.detected_frequency
    )


def test_the_frequency_contract_holds():
    assert _FREQ_CONTRACT.check(detect_filing_frequency) == len(_FREQ_EXPECTED) + 1


def test_the_frequency_thresholds():
    assert detect_filing_frequency(_FREQ_QUARTERLY) == "quarterly"
    assert detect_filing_frequency(_FREQ_SEMI) == "semiannual"
    assert detect_filing_frequency(_FREQ_ANNUAL) == "annual"
    assert detect_filing_frequency(_FREQ_LONG) == "unknown"
    assert detect_filing_frequency(_FREQ_ONE) == "unknown"
    assert detect_filing_frequency([]) == "unknown"


def test_the_next_date_contract_holds():
    assert _NEXT_CONTRACT.check(predict_next_filing_date) == 5


def test_the_quarterly_prediction():
    out = predict_next_filing_date(_R_Q, _REF)
    assert out["next_expected_date"] == "2024-09-26"
    assert out["days_until"] == 87
    assert out["confidence"] == 0.9
    assert out["frequency_basis"] == "quarterly"


def test_the_confidence_ladder():
    assert predict_next_filing_date(_R_Q75, _REF)["confidence"] == 0.8
    assert predict_next_filing_date(_R_A40, _REF)["confidence"] == 0.5
    assert predict_next_filing_date(_R_WEIRD, _REF)["confidence"] == 0.8


def test_the_unknown_frequency_uses_90_days():
    out = predict_next_filing_date(_R_WEIRD, _REF)
    assert out["next_expected_date"] == "2024-08-03"  # 2024-03-31 + 126 days
    assert out["days_until"] == 33


def test_the_no_dates_case():
    out = predict_next_filing_date(_R_NODATE, _REF)
    assert out["available"] is False
    assert "no filing dates" in out["error"]


def test_the_contract_refuses_the_quarterly_period_mutation():
    def wrong_period(result, reference_date=None):
        """Bad: the quarterly period is 90 trading days instead of 63."""
        from operator1.features.filing_calendar import FilingCalendarResult

        r = predict_next_filing_date(result, reference_date)
        if r.get("available"):
            # recompute with 90*1.4 = 126 calendar days
            latest = max(result.filing_dates) if result.filing_dates else None
            if latest is not None:
                nxt = pd.Timestamp(latest) + pd.Timedelta(days=126)
                ref = reference_date if reference_date is not None else pd.Timestamp.now()
                while nxt < ref:
                    nxt += pd.Timedelta(days=126)
                r["next_expected_date"] = nxt.strftime("%Y-%m-%d")
                r["days_until"] = (nxt - ref).days
        _ = FilingCalendarResult
        return r

    got = wrong_period(_R_Q, _REF)
    assert got["next_expected_date"] != "2024-09-26"
    try:
        _NEXT_CONTRACT.check(wrong_period)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong period.
        pass
    else:
        raise AssertionError("the clause accepted the wrong period")


def test_the_contract_refuses_the_confidence_floor_mutation():
    def flat_confidence(result, reference_date=None):
        """Bad: always reports 0.7 confidence regardless of coverage."""
        out = predict_next_filing_date(result, reference_date)
        if out.get("available"):
            out["confidence"] = 0.7
        return out

    got = flat_confidence(_R_Q, _REF)
    assert got["confidence"] != 0.9
    try:
        _NEXT_CONTRACT.check(flat_confidence)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the flat confidence.
        pass
    else:
        raise AssertionError("the clause accepted the flat confidence")
