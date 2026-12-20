"""R112: `sga_bloat_factor` was documented, accepted, and never used.

`compute_vanity_percentage(df, sga_bloat_factor=1.2)` documented the parameter as
"Multiplier above industry median SGA ratio", and `_sga_bloat_v2` -- the only thing
that could apply it -- took no such argument and used a hardcoded `-1.0` excess. A
caller passing 1.2 got exactly the 1.0 behaviour: the R79/R80 computed-then-dropped
class in a parameter position.

Production takes the FALLBACK branch (no `industry_median_sga_ratio` column is ever
produced -- grep finds no writer), so threading the documented default changes no
published number today; it only makes the argument mean what its docstring says.
"""

from __future__ import annotations

import inspect

import numpy as np
import pandas as pd

from operator1.analysis.vanity import _sga_bloat_v2, compute_vanity_percentage


def _df(with_median: bool) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=10, freq="B")
    d = {
        "sga_expenses": [0.345] * 10,  # 15% above a 0.30 median
        "revenue": [1.0] * 10,
        "operating_margin": [0.2] * 10,
    }
    if with_median:
        d["industry_median_sga_ratio"] = [0.30] * 10
    return pd.DataFrame(d, index=idx)


def test_the_helper_accepts_the_factor_the_caller_has_been_passing() -> None:
    """Pre-fix `_sga_bloat_v2` took only `df`, so the argument had nowhere to go."""
    sig = inspect.signature(_sga_bloat_v2)
    assert "sga_bloat_factor" in sig.parameters, (
        "_sga_bloat_v2 cannot receive the factor compute_vanity_percentage documents"
    )


def test_a_higher_factor_requires_more_excess_before_scoring() -> None:
    """With the median present, 1.2 must score 0 where 1.0 scored positive."""
    df = _df(with_median=True)
    at_one = float(_sga_bloat_v2(df, 1.0).dropna().iloc[-1])
    at_doc = float(_sga_bloat_v2(df, 1.2).dropna().iloc[-1])
    assert at_one > 0, "precondition: 15% above the median scores at factor 1.0"
    assert at_doc == 0.0, (
        f"factor 1.2 (the documented default) still scored {at_doc}; the multiplier is not applied"
    )


def test_the_production_branch_is_unchanged_by_threading_the_default() -> None:
    """No median column is ever produced, so today's numbers must not move."""
    df = _df(with_median=False)
    assert np.isclose(
        float(_sga_bloat_v2(df, 1.0).dropna().iloc[-1]),
        float(_sga_bloat_v2(df, 1.2).dropna().iloc[-1]),
    ), "threading the factor changed the fallback-branch score; production must stay stable"


def test_the_public_entry_point_forwards_it() -> None:
    """compute_vanity_percentage's documented argument must reach the helper."""
    src = inspect.getsource(compute_vanity_percentage)
    assert "_sga_bloat_v2(result, sga_bloat_factor)" in src, (
        "compute_vanity_percentage still calls _sga_bloat_v2 without the factor"
    )
