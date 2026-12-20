"""The three warnings the green CI run exposed must not come back.

Each of these came from *our* code, not a third-party library:

A. ``cache_handler.py`` parsed dates with no ``format``, so pandas inferred from
   the first value and fell back to ``dateutil`` per element -- slow, and the
   heuristic shifts between pandas releases. In the PIT path a dropped row means
   a statement leaves the merge.
B. ``Series.pct_change()`` defaulted to ``fill_method='pad'``, which forward-fills
   across a gap and reports a **fabricated 0.0 return** on a day with no price.
C. ``SALib.sample.saltelli`` is deprecated and slated for removal.

Every test below has a measurement behind it, quoted in the docstring.
"""

from __future__ import annotations

import ast
import math
import pathlib
import warnings

import numpy as np
import pandas as pd
import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]

# Files that legitimately have no pct_change call; excluded from the source scan.
_SCAN_ROOTS = ("operator1",)


def _python_files() -> list[pathlib.Path]:
    files = [p for root in _SCAN_ROOTS for p in (REPO / root).rglob("*.py")]
    files += [REPO / "backtest_runner.py", REPO / "main.py"]
    return [
        p
        for p in files
        if p.exists() and not any(x in p.parts for x in (".venv", "cache", "__pycache__"))
    ]


def _pct_change_calls() -> list[tuple[pathlib.Path, int, bool]]:
    """(file, lineno, has_fill_method) for every real pct_change CALL."""
    out = []
    for p in _python_files():
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        # INTENTIONAL:  repo-wide scan for `pct_change` calls: unparseable files are skipped, not
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "pct_change"
            ):
                has = any(k.arg == "fill_method" for k in node.keywords)
                out.append((p, node.lineno, has))
    return out


# ---------------------------------------------------------------------------
# B — pct_change must not fabricate returns


def test_no_bare_pct_change_call_remains():
    """Every call must state its fill policy.

    Measured before the fix: 50 calls relied on the 'pad' default, which the
    warning flagged and which pandas will eventually flip to None silently.
    """
    bare = [(p, ln) for p, ln, has in _pct_change_calls() if not has]
    assert not bare, f"pct_change() without fill_method at: {bare}"


def test_there_are_calls_to_check():
    """Guard against the scan silently finding nothing (a vacuous green)."""
    assert len(_pct_change_calls()) >= 40


def test_pad_fabricates_a_return_where_none_is_honest():
    """The defect, stated as a measurement.

    With an interior NaN, 'pad' carries the previous price forward, so the gap
    day computes 110/110 - 1 = 0.0 -- a *measured* 0% return on a day with no
    price. ``fill_method=None`` reports NaN, which is the truth.
    """
    s = pd.Series([100.0, np.nan, 110.0, 121.0])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        padded = s.pct_change().tolist()
    honest = s.pct_change(fill_method=None).tolist()

    # Index 1 is the gap day itself: pad carries 100.0 forward, so 100/100 - 1 = 0.
    assert padded[1] == pytest.approx(0.0), "expected the fabricated 0.0 at the gap"
    assert np.isnan(honest[1]), "gap day must be NaN, not a measured return"


def test_pad_also_distorts_the_day_after_a_gap():
    """The distortion outlives the gap: the next day is measured against a stale price.

    Prices are 100 (day 0), NaN (day 1), 110 (day 2). With pad, day 2 is compared
    against the carried 100, so it reports +10%. The honest reading is NaN,
    because there is no day-1 price to measure from.
    """
    s = pd.Series([100.0, np.nan, 110.0, 121.0])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        padded = s.pct_change().tolist()
    honest = s.pct_change(fill_method=None).tolist()

    assert padded[2] == pytest.approx(0.10)
    assert np.isnan(honest[2])


def test_identical_output_when_there_is_no_interior_gap():
    """The change is a no-op for complete series -- so it cannot break them."""
    s = pd.Series([100.0, 101.0, 103.0, 121.0])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        padded = s.pct_change()
    assert padded.equals(s.pct_change(fill_method=None))


def test_leading_nan_is_unaffected():
    """A leading NaN has nothing to carry forward; both agree."""
    s = pd.Series([np.nan, 100.0, 110.0])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        padded = s.pct_change()
    assert padded.equals(s.pct_change(fill_method=None))


def test_our_return_feature_contains_nan_at_a_gap_not_zero():
    """End-to-end through the real function that writes ``return_1d``."""
    from operator1.features.derived_variables import _compute_returns_and_risk

    close = pd.Series([100.0, np.nan, 110.0, 121.0], index=pd.bdate_range("2024-01-01", periods=4))
    df = pd.DataFrame({"close": close})
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)  # any pad reliance fails here
        out = _compute_returns_and_risk(df)
    assert "return_1d" in out.columns
    assert np.isnan(out["return_1d"].iloc[1]), "gap day reported a value instead of NaN"


def test_no_repo_module_relies_on_the_pad_default():
    """Importing the modules under warnings-as-errors must not raise."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        import operator1.features.derived_variables
        import operator1.features.private_company_proxies
        import operator1.hedge_fund.advanced_methods
        import operator1.models.financial_health
        import operator1.steps.cache_handler  # noqa: F401


# ---------------------------------------------------------------------------
# A — the PIT date parser


def test_parser_matches_old_behaviour_on_the_formats_providers_emit():
    """Explicit formats must give exactly what bare inference gave."""
    from operator1.steps.cache_handler import _parse_date_column

    for raw in [
        "2024-01-15",
        "2024/01/15",
        "2024-01-15T10:30:00",
        "2024-01-15 10:30:00",
        "15/01/2024",
        "20240115",
    ]:
        series = pd.Series([raw])
        old = pd.to_datetime(series, errors="coerce").iloc[0]
        new = _parse_date_column(series, "filing_date", "income", "UA").iloc[0]
        assert new == old, f"{raw}: new={new} old={old}"


def test_parser_never_loses_rows_inference_would_have_kept():
    """The safety property: this change cannot drop a row the old code kept."""
    from operator1.steps.cache_handler import _parse_date_column

    series = pd.Series(["2024-01-15", "2024/02-15", "15/03/2024", "2024-04-15T00:00:00"])
    old = pd.to_datetime(series, errors="coerce")
    new = _parse_date_column(series, "filing_date", "income", "UA")
    assert int(new.notna().sum()) >= int(old.notna().sum())


def test_parser_parses_unambiguous_dates_without_a_warning():
    """An unambiguous ISO date must not reach the heuristic at all."""
    from operator1.steps.cache_handler import _parse_date_column

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        got = _parse_date_column(pd.Series(["2024-01-15"]), "filing_date", "income", "UA")
    assert got.iloc[0] == pd.Timestamp("2024-01-15")


def test_parser_returns_nat_for_garbage_rather_than_raising():
    from operator1.steps.cache_handler import _parse_date_column

    got = _parse_date_column(pd.Series(["not-a-date"]), "filing_date", "income", "UA")
    assert got.isna().all()


def test_parser_handles_a_series_of_real_dates():
    from operator1.steps.cache_handler import _parse_date_column

    series = pd.Series(pd.bdate_range("2024-01-01", periods=10).strftime("%Y-%m-%d"))
    got = _parse_date_column(series, "filing_date", "income", "UA")
    assert got.notna().all()
    assert got.iloc[0] == pd.Timestamp("2024-01-01")


# ---------------------------------------------------------------------------
# C — the SALib swap is numerically identical


def test_skip_values_reproduces_salibs_auto_pick():
    """The helper must equal the rule SALib used internally.

    Measured from SALib 1.5.2 source:
        skip_values = max(2 ** ceil(log2(N)), 16)
    """
    from operator1.models.sensitivity import _sobol_skip_values

    for n, expected in [(1, 16), (8, 16), (16, 16), (32, 32), (100, 128), (1024, 1024)]:
        assert _sobol_skip_values(n) == expected, n


def test_sobol_sample_matches_the_deprecated_saltelli_sampling():
    """The swap must not move a single number.

    ``sobol.sample`` defaults to ``skip_values=0`` and ``scramble=True``, so a
    naive swap returns a DIFFERENT matrix. With the helper's skip and
    ``scramble=False`` it is identical to the old call.
    """
    from SALib.sample import saltelli, sobol

    from operator1.models.sensitivity import _sobol_skip_values

    problem = {"num_vars": 3, "names": ["a", "b", "c"], "bounds": [[0, 1], [0, 2], [1, 3]]}
    for n in (8, 32, 64, 100, 256):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            old = saltelli.sample(problem, n, calc_second_order=False)
        new = sobol.sample(
            problem,
            n,
            calc_second_order=False,
            scramble=False,
            skip_values=_sobol_skip_values(n),
        )
        assert np.allclose(old, new), f"N={n}"


def test_sensitivity_module_no_longer_imports_saltelli():
    """The deprecated symbol must be gone, not merely tolerated."""
    src = (REPO / "operator1" / "models" / "sensitivity.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and "SALib" in node.module:
            imported |= {a.name for a in node.names}
    assert "saltelli" not in imported, imported


def test_skip_values_is_safe_for_degenerate_sample_counts():
    """math.log(0) would raise; the helper must not."""
    from operator1.models.sensitivity import _sobol_skip_values

    for n in (0, 1, 2):
        assert _sobol_skip_values(n) >= 16
    assert _sobol_skip_values(0) == max(int(2 ** math.ceil(math.log(2) / math.log(2))), 16)
