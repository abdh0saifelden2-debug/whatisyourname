"""R528: three-hundred-and-nineteenth contract -- the filing-calendar's next-filing
prediction must reach the readers that ask for it, under the name its producer emits.

**DEFECT FOUND AND FIXED (R528): the getattr-default class R523 opened. A
`getattr(obj, "attr", default)` whose attribute exists on NO object of that type
silently returns the default forever, so the branch behind it is unreachable and the
code still reads as if it handled the case.**

Measured before the fix, on a real `FilingCalendarResult` from
`analyze_filing_calendar`:

    hasattr(result, "next_expected_filing")            -> False
    getattr(result, "next_expected_filing", None)      -> None   (ALWAYS)

Three readers do exactly that:

    hedge_fund/fusion.py:424   derive_catalyst_regime -> days_to is ALWAYS None
    hedge_fund/engine.py:793   days_to_next_filing    -> never set
    features/event_calendar.py:305  the predicted filing never enters the event list

`compute_catalyst_weight_regime(None, age)` can only return `normal` or `post_catalyst`,
so **the `catalyst_zone` / `pre_catalyst` branches were unreachable** -- the whole
catalyst-timing feature was dead while its tests passed, because the tests build a
`_Calendar` stand-in that DOES carry the attribute (`tests/test_catalyst_tier_weighting.py:66`).

The same defect in the dict half of the class: `predict_next_filing_date` emits
`next_expected_date` (`features/filing_calendar.py:426`) while four readers asked for
`predicted_date`, a key nothing in the repo writes:

    report_generator.py:4091, :5176, :5178   the row rendered "N/A" / never rendered
    features/event_calendar.py:307           the filing event never added

Fixed: the dataclass carries `next_expected_filing`, `analyze_filing_calendar` fills it
from the one producer (`predict_next_filing_date`, using the same `today` the rest of
the function uses), and the four readers ask for the key that exists.

**The model-input consequence, stated:** the fix makes the catalyst regime reachable and
puts a predicted filing into `days_to_next_event`, which the prediction aggregator reads
(`prediction_aggregator.py:4035`). Measured on a synthetic quarterly filer:
`days_to_next_event` 35 -> 2, `next_event_type` fomc -> filing,
`event_uncertainty_premium` 1.0 -> 2.0, `event_density_30d` 0 -> 1. That is why this
file asserts the CHAIN, and why the tier weighting stays behind its own opt-in flag
(R12).

Pinned (clause 24 / Rattle): `requires` states the input shape; `ensures` states the
RULE -- every reader that asks the calendar for its next filing must get a dict whose
date key is the one the producer writes, and the catalyst derivation must be able to
return a non-`normal` regime; the cases cover a filer with dates and an empty calendar;
the last test substitutes the pre-fix body and REQUIRES THE CLAUSE to refuse it.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.features.filing_calendar import (
    FilingCalendarResult,
    analyze_filing_calendar,
    predict_next_filing_date,
)
from operator1.hedge_fund.fusion import compute_catalyst_weight_regime, derive_catalyst_regime

#: The key the producer writes. Asserted here rather than imported so a rename on either
#: side is a test failure and not a silent divergence (this whole defect IS a rename).
_PRODUCER_DATE_KEY = "next_expected_date"

_REF = date(2025, 6, 25)


def _quarterly_cache() -> pd.DataFrame:
    """A synthetic quarterly filer: statement columns step on four report dates."""
    idx = pd.bdate_range("2024-01-01", "2025-06-30")
    df = pd.DataFrame({"total_assets": np.nan, "revenue": np.nan}, index=idx)
    for i, d in enumerate(["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31", "2025-03-31"]):
        df.loc[d:, "total_assets"] = 1000 + i * 100
        df.loc[d:, "revenue"] = 500 + i * 50
    return df


def _result_with_prediction() -> FilingCalendarResult:
    return analyze_filing_calendar(
        _quarterly_cache(), market_id="us_sec_edgar", today=pd.Timestamp(_REF).date()
    )


def _result_empty() -> FilingCalendarResult:
    """A calendar with no filing dates: the prediction legitimately says available=False."""
    idx = pd.bdate_range("2024-01-01", "2025-06-30")
    df = pd.DataFrame({"total_assets": 1.0}, index=idx)
    return analyze_filing_calendar(df, market_id="us_sec_edgar", today=pd.Timestamp(_REF).date())


def _requires(result) -> bool:
    return isinstance(result, FilingCalendarResult)


def _ensures(args, _kwargs, result) -> bool:
    """The RULE: the attribute exists, and what it holds uses the producer's key.

    A dict that says `available: True` MUST carry the date key the producer writes;
    asking for a key nobody emits is the defect. An unavailable dict is fine.
    """
    if not isinstance(result, dict):
        return False
    if not result.get("available"):
        return True
    return bool(result.get(_PRODUCER_DATE_KEY))


def _cases():
    return (_result_with_prediction(), _result_empty())


def _contract() -> Contract:
    """A factory: the case objects are fresh per check (the R390 shape)."""
    return Contract(
        name="FilingCalendarResult.next_expected_filing",
        requires=_requires,
        ensures=_ensures,
        cases=_cases(),
    )


# ---------------------------------------------------------------------------
# 1. The attribute exists at all (pre-fix: hasattr was False)
# ---------------------------------------------------------------------------


def test_the_result_carries_the_prediction_attribute():
    """The discriminator: before R528 `hasattr(result, "next_expected_filing")` was False."""
    r = _result_with_prediction()
    assert hasattr(r, "next_expected_filing"), (
        "the field the three readers getattr is gone -- they would silently read None again"
    )


def test_the_contract_holds():
    assert _contract().check(lambda res: res.next_expected_filing) == 2


def test_a_quarterly_filer_predicts_a_date_under_the_producer_key():
    """The value the report and the event calendar now actually render."""
    pred = _result_with_prediction().next_expected_filing
    assert pred["available"] is True
    assert pred[_PRODUCER_DATE_KEY]
    assert "predicted_date" not in pred, (
        "the reader-side phantom key leaked back into the producer's dict"
    )


def test_the_producer_and_the_readers_agree_on_the_date_key():
    """A rename on either side is the defect, so assert the literal key."""
    pred = _result_with_prediction().next_expected_filing
    assert sorted(pred) == sorted(
        ["available", _PRODUCER_DATE_KEY, "days_until", "confidence", "frequency_basis"]
    )


# ---------------------------------------------------------------------------
# 2. The consumers that were unreachable are reachable
# ---------------------------------------------------------------------------


def test_the_catalyst_regime_can_now_be_non_normal():
    """Pre-fix this was ALWAYS `normal`: `days_to` was always None."""
    days_to, _days_since, regime = derive_catalyst_regime(_result_with_prediction())
    assert days_to is not None, "days_to is still None -- the getattr is reading nothing"
    assert regime in {"catalyst_zone", "pre_catalyst", "post_catalyst", "normal"}
    assert regime != "normal" or days_to > 30, (
        f"days_to={days_to} must produce a non-normal regime when it is inside 30 days"
    )


def test_the_regime_follows_the_measured_days_to():
    """The rule, not just non-None: 2 days -> catalyst_zone, 20 -> pre_catalyst."""
    assert compute_catalyst_weight_regime(2, None) == "catalyst_zone"
    assert compute_catalyst_weight_regime(20, None) == "pre_catalyst"
    assert compute_catalyst_weight_regime(None, None) == "normal"


def test_an_absent_calendar_still_yields_normal():
    """The legitimate fallback must survive the fix."""
    assert derive_catalyst_regime(None)[2] == "normal"


def test_the_predicted_filing_enters_the_event_list():
    """`event_calendar.py` read `predicted_date` and so never added the filing event."""
    from operator1.features.event_calendar import NO_EARNINGS_DATE, compute_event_calendar_features

    r = _result_with_prediction()
    _, ev = compute_event_calendar_features(
        _quarterly_cache(),
        filing_calendar_result=r,
        reference_date=_REF,
        earnings_date_override=NO_EARNINGS_DATE,
    )
    assert ev.next_event_type == "filing", (
        f"the predicted filing never reached the event list (nearest was {ev.next_event_type!r})"
    )
    assert ev.days_to_next_event is not None and ev.days_to_next_event <= 30


def test_the_report_renders_the_date_not_na():
    """`report_generator` asked for `predicted_date` and rendered N/A."""
    from operator1.report.report_generator import _build_filing_calendar_section

    pred = _result_with_prediction().next_expected_filing
    profile = {
        "filing_calendar": {
            "available": True,
            "expected_frequency": "quarterly",
            "detected_frequency": "quarterly",
            "expected_filings_2yr": 8,
            "actual_filings_2yr": 5,
            "coverage_ratio": 0.6,
            "latest_filing_age_days": 86,
            "is_stale": False,
            "gaps": [],
            "next_expected_filing": pred,
        }
    }
    out = _build_filing_calendar_section(profile)
    assert pred[_PRODUCER_DATE_KEY] in out
    assert "N/A" not in out.split("Next Expected Filing:")[-1].splitlines()[0]


# ---------------------------------------------------------------------------
# 3. The point-in-time seam this field inherits
# ---------------------------------------------------------------------------


def test_the_reference_date_is_threaded_not_the_wall_clock():
    """`today` must reach the prediction: a 2024 reference must not predict 2027.

    Measured pre-fix at the two production call sites (both omitted `today`):
    `latest_filing_age_days` read 823 for a 2024 window.
    """
    idx = pd.bdate_range("2024-01-01", "2024-12-31")
    df = pd.DataFrame({"total_assets": np.nan}, index=idx)
    for i, d in enumerate(["2024-03-31", "2024-06-30", "2024-09-30"]):
        df.loc[d:, "total_assets"] = 1000 + i * 100
    pit = analyze_filing_calendar(df, market_id="us_sec_edgar", today=date(2024, 9, 30))
    assert pit.latest_filing_age_days == 0
    assert pit.next_expected_filing[_PRODUCER_DATE_KEY].startswith("2024"), (
        "the prediction used the wall clock, not the reference date"
    )


def test_no_reference_date_keeps_the_live_default():
    """`today=None` must still mean "now" -- the production default is preserved."""
    idx = pd.bdate_range("2024-01-01", "2024-12-31")
    df = pd.DataFrame({"total_assets": np.nan}, index=idx)
    df.loc["2024-03-31":, "total_assets"] = 1000.0
    live = analyze_filing_calendar(df, market_id="us_sec_edgar")
    assert live.latest_filing_age_days > 100, "the None default stopped meaning 'today'"


# ---------------------------------------------------------------------------
# 4. Clause 12: prove the clause can fail
# ---------------------------------------------------------------------------


def test_the_contract_refuses_the_pre_fix_body():
    """Clause 24 / Rattle: the pre-fix reader returned None for the attribute.

    The pre-fix STATE is reproduced by deleting the instance attribute -- with the field
    present, a plain `getattr(result, "next_expected_filing", None)` would find it and the
    check would pass, which is exactly why the defect was invisible for so long.
    """

    def pre_fix_getter(result):
        return getattr(result, "next_expected_filing", None)

    with pytest.raises(ContractViolation):
        _contract().check(_result_with_prediction)
    # and the same reader against an object in the pre-fix state:
    stripped = _result_with_prediction()
    del stripped.next_expected_filing
    assert pre_fix_getter(stripped) is None, "the pre-fix state is not being reproduced"
    assert not _ensures((stripped,), {}, pre_fix_getter(stripped))


def test_the_contract_refuses_a_dict_with_the_phantom_key():
    """A dict carrying `predicted_date` instead of the producer's key is the defect."""

    def wrong_key(result):
        return {"available": True, "predicted_date": "2025-06-27"}

    with pytest.raises(ContractViolation):
        _contract().check(wrong_key)


def test_the_producer_is_the_only_writer_of_the_key():
    """One producer (clause 14): the key is WRITTEN in exactly one place.

    Counts writes (a dict literal carrying the key, or a subscript store), not mentions --
    the readers must mention it, and a mention count would fail on them.
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    writers: list[str] = []
    for py in root.rglob("*.py"):
        if any(part in py.parts for part in (".git", ".venv", "cache", "__pycache__")):
            continue
        if str(py).startswith(str(root / "tests")):
            continue
        try:
            tree = ast.parse(py.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            # INTENTIONAL: a file this scan cannot parse contributes no writers, which makes
            # the "exactly one writer" assertion fail (over-report), never hide a second
            # writer. Gate step 3 compiles the whole tree, so a real syntax error is a gate
            # failure already.
            continue
        rel = py.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                if any(
                    isinstance(k, ast.Constant) and k.value == _PRODUCER_DATE_KEY for k in node.keys
                ):
                    writers.append(f"{rel}:{node.lineno}")
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
                sl = node.slice
                if isinstance(sl, ast.Constant) and sl.value == _PRODUCER_DATE_KEY:
                    writers.append(f"{rel}:{node.lineno}")
    assert len(writers) == 1, f"the producer key is written in more than one place: {writers}"
    assert writers[0].startswith("operator1/features/filing_calendar.py"), writers


def test_predict_next_filing_date_still_emits_the_documented_keys():
    """The producer's contract is unchanged by the fix."""
    r = FilingCalendarResult(
        detected_frequency="quarterly",
        filing_dates=["2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31"],
    )
    r.coverage_ratio = 0.95
    out = predict_next_filing_date(r, reference_date=pd.Timestamp("2025-01-15"))
    assert out["available"] is True
    assert _PRODUCER_DATE_KEY in out
    assert "predicted_date" not in out
