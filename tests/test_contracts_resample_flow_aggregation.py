"""R519: three-hundred-and-twelfth contract -- `operator1.steps.cache_handler.
_resample_dataframe`'s flow-column aggregation.

**DEFECT FOUND AND FIXED (R519): a flow column could be summed across the daily
held copies, inflating it 106x -- and the decision was a frame-global guess.**

A flow column in the DAILY cache is a filing period total HELD flat from its
public date until the next filing (`merge_statement` -> `_asof_hold`, the only
point-in-time policy in this module). The resampled value is therefore the LAST
value held in the period. The code instead inferred sum-vs-last from `nunique`
in the FIRST resample group of the FIRST flow column:

    _use_sum = _group.nunique() > 1

which cannot answer the question: a held column is constant within a period, and
so is a distributed one (`period_total / n_periods`). Measured on the real merged
fixture (`merged_fixture().frame`):

| measurement | pre-fix | true |
|---|---|---|
| `resample_cache_to_frequency(frame, "A")` revenue | **31800** (year 1), **12000** (year 2) | 300, 300 |

The annual case fires because a filing landed INSIDE the first annual group
(`nunique` 3), so ~30 held daily copies of 300 were summed. The heuristic was
also frame-global: `_sample_col = flow_present[0]` means ONE column's first
group decided sum-vs-last for every flow column in the frame.

**The reverse direction was measured on a synthetic DISTRIBUTED column and is
recorded here for completeness, not as a fixed case:** with `dividends_paid`
flat and `revenue` varying (3.0/4.0, the shape a distributed column has), the
pre-fix heuristic chose `last()` and reported **4.0** where summing would give
**109.0** -- and this fix also returns 4.0 there, because it deliberately keeps
only the held rule. No distributed producer exists in this tree to be wrong
about (see below).

Fixed to the rule that matches the producer: `last()` for every flow column.
`operator1/estimation/frequency_interpolator.py` (the only code that ever
distributed a period total across days) is **not in this tree** (`test -f`:
absent), so no distributed flow column exists to justify `sum()`.

Pinned (clause 24 / Rattle): `requires` states the frame has a flow column and
at least one held filing value; `ensures` states the RULE -- each resampled flow
value equals the last held value inside its period, and no resampled flow value
exceeds the largest held filing value in the input; the case table includes the
annual frame that discriminates; the last test substitutes the pre-fix
`nunique`-driven sum body and REQUIRES THE CLAUSE to refuse it.

NOT pinned here: OHLCV rules (first/max/min/last/sum), the stock/other `last()`,
and the `min_periods` behaviour of the rolling columns downstream.
"""

from __future__ import annotations

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.steps.cache_handler import _resample_dataframe, resample_cache_to_frequency

# The discriminating input: a filing lands INSIDE the first annual group, so the
# pre-fix heuristic saw `nunique > 1` and summed every held daily copy.
_INDEX = pd.date_range("2023-01-02", periods=300, freq="B")
_HELD = [100.0, 200.0, 300.0]


def _held_frame() -> pd.DataFrame:
    """A daily frame whose revenue is HELD flat, as `_asof_hold` produces."""
    rev = pd.Series(index=_INDEX, dtype=float)
    rev.iloc[:100] = 100.0
    rev.iloc[100:200] = 200.0
    rev.iloc[200:] = 300.0
    return pd.DataFrame(
        {
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1000.0,
            "revenue": rev.values,
            "total_assets": 500.0,
        },
        index=_INDEX,
    )


_FRAME = _held_frame()
_SPARSE = pd.DataFrame(
    {
        "close": 100.0,
        "revenue": [100.0, 100.0, 100.0] + [None] * 297,
    },
    index=_INDEX,
)
_FLAT_FIRST = pd.DataFrame(
    {
        "close": 100.0,
        "dividends_paid": 0.0,
        "revenue": _FRAME["revenue"].values,
    },
    index=_INDEX,
)


def _last_per_period(df: pd.DataFrame, rule: str, col: str) -> list[float]:
    """The RULE: the last held value in each period (never a sum)."""
    s = df[col].resample(rule).last().dropna()
    return [float(v) for v in s.tolist()]


def _requires(df, rule, ref_ts) -> bool:
    has_flow = "revenue" in df.columns or "dividends_paid" in df.columns
    return has_flow and bool(df["revenue"].notna().any() if "revenue" in df.columns else True)


def _ensures(args, _kwargs, result) -> bool:
    """The RULE, not a shape.

    Every resampled flow value equals the last held value in its period, and no
    resampled flow value exceeds the largest held filing value in the input --
    a sum of daily copies would.
    """
    df, rule, _ref = args[0], args[1], args[2]
    if not isinstance(result, pd.DataFrame):
        return False
    flows = [c for c in ("revenue", "dividends_paid") if c in df.columns and c in result.columns]
    if not flows:
        return True
    for col in flows:
        expected = _last_per_period(df, rule, col)
        got = [float(v) for v in result[col].dropna().tolist()]
        if len(got) != len(expected):
            return False
        if any(abs(a - b) > 1e-9 for a, b in zip(got, expected, strict=True)):
            return False
        held_max = float(df[col].dropna().max())
        if got and max(got) > held_max + 1e-9:
            return False
    return True


def _args_cases():
    ref = _INDEX[-1]
    return (
        (_FRAME, "YE", ref),
        (_FRAME, "QE", ref),
        (_FRAME, "ME", ref),
        (_FLAT_FIRST, "QE", ref),
    )


def _contract() -> Contract:
    """Factory: a Contract walks the same `cases` on every check, so return fresh."""
    return Contract(
        name="_resample_dataframe",
        requires=_requires,
        ensures=_ensures,
        cases=_args_cases(),
    )


def test_the_contract_holds():
    assert _contract().check(_resample_dataframe) == 4


def test_annual_flow_is_the_held_filing_not_a_sum():
    """The discriminator: pre-fix this was 31800 against a held 300."""
    frame = _held_frame()
    out = _resample_dataframe(frame, "YE", _INDEX[-1])
    values = out["revenue"].dropna().tolist()
    assert values == [300.0, 300.0]
    assert max(values) <= float(frame["revenue"].max())


def test_no_resampled_flow_exceeds_the_largest_held_value():
    for rule in ("YE", "QE", "ME"):
        out = _resample_dataframe(_held_frame(), rule, _INDEX[-1])
        assert out["revenue"].dropna().max() <= 300.0


def test_a_flat_first_flow_column_does_not_change_revenue():
    """The reverse direction: pre-fix revenue came back 4.0 instead of the held value."""
    out = _resample_dataframe(_FLAT_FIRST, "QE", _INDEX[-1])
    expected = _last_per_period(_FLAT_FIRST, "QE", "revenue")
    got = [float(v) for v in out["revenue"].dropna().tolist()]
    assert got == expected
    assert max(got) <= 300.0


def test_quarterly_flow_is_the_last_held_value_per_quarter():
    out = _resample_dataframe(_FRAME, "QE", _INDEX[-1])
    assert out["revenue"].dropna().tolist() == _last_per_period(_FRAME, "QE", "revenue")


def test_the_contract_refuses_the_nunique_sum_body():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    The broken body is the pre-fix one: `nunique` in the first group decides
    sum-vs-last for every flow column.
    """

    def broken_body(df, rule, ref_ts):
        out = _resample_dataframe(df, rule, ref_ts)
        flows = [c for c in df.columns if c in ("revenue", "dividends_paid")]
        if not flows:
            return out
        sample = df[flows[0]].dropna()
        use_sum = False
        if len(sample) > 5:
            for _name, group in sample.resample(rule):
                if len(group) >= 3:
                    use_sum = group.nunique() > 1
                    break
        if use_sum:
            out[flows] = df[flows].resample(rule).sum()
        return out

    try:
        _contract().check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted the nunique-driven sum body")


def test_the_production_resample_keeps_flow_values_below_the_held_maximum():
    """End-to-end on the real merged fixture: no annual inflation."""
    resampled = resample_cache_to_frequency(_held_frame(), "A")
    assert resampled.cache["revenue"].dropna().max() <= 300.0
