"""Return metrics: one accumulation convention, one annualisation source (O1/O2).

Research: `plans/output-reporting-expert-research.md`. The donor structure is Qlib's
`contrib/evaluate.py:risk_analysis(r, N=None, freq="day", mode="sum"|"product")`,
which returns exactly five metrics and makes the accumulation convention an
**explicit parameter**. Qlib's own docstring says why: *"Qlib tries to cumulate
returns by summation instead of production to avoid the cumulated curve being
skewed exponentially."*

Two defects this file pins, both measured in `profile_builder._build_historical_section`:

**O1 — mixed conventions in one ratio.** The old code computed

    annualised_return = (1 + total_return) ** (1/years) - 1   # geometric
    annualised_vol    = daily_returns.std() * 252 ** 0.5      # arithmetic
    sharpe            = annualised_return / annualised_vol

A geometric numerator over an arithmetic denominator is not any standard Sharpe.
The fix parameterises `mode` and derives both legs from it.

**O2 — annualisation bypassed the repo's existing registry.** Measured across
`operator1/` (excluding `freq_constants.py`): 8 hardcoded `sqrt(252)`-style sites in
5 files, **none** of which imported `freq_constants`. Under a weekly run that
annualises weekly sigma by sqrt(252) instead of sqrt(52) — off by
`sqrt(252/52) ~ 2.2x`. `get_vol_annualization()` already existed for this.
"""

from __future__ import annotations

import pathlib
import re

import numpy as np
import pandas as pd
import pytest

from operator1.freq_constants import (
    get_periods_per_year,
    get_vol_annualization,
    use_freq,
)
from operator1.json_safe import SAFE_FLOAT_DECIMALS
from operator1.report.profile_builder import _build_historical_section

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _cache(periods: int = 300, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2023-01-01", periods=periods, freq="D")
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.012, periods)))
    return pd.DataFrame({"close": close}, index=idx)


# ---------------------------------------------------------------------------
# O1 — the default must preserve published numbers exactly
# ---------------------------------------------------------------------------


def test_product_mode_reproduces_the_previous_formulas() -> None:
    """The non-destruction guarantee for the *default*.

    `mode="product"` was this section's existing convention, so it must reproduce
    the old arithmetic to the last bit. Measured on this fixture: return delta
    0.0e+00 and vol delta 0.0e+00. A tolerance would hide a changed convention,
    which is the entire point of the test.
    """
    cache = _cache()
    section = _build_historical_section(cache, "product")

    close = cache["close"]
    daily = close.pct_change(fill_method=None).dropna()
    total_return = (close.iloc[-1] - close.iloc[0]) / close.iloc[0]
    years = len(daily) / 252.0

    old_return = (1 + total_return) ** (1 / years) - 1
    old_vol = float(daily.std()) * (252**0.5)

    # EXACT equality against the ROUNDED expectation, not a tolerance: R106 made
    # `safe_float` round to `SAFE_FLOAT_DECIMALS` (6) so the shipped profile JSON
    # stops carrying float repr, and this section's values go through it. The
    # convention check is still exact -- only the precision is the documented one.
    assert section["return_annualized"] == round(old_return, SAFE_FLOAT_DECIMALS)
    assert section["volatility_annualized"] == round(old_vol, SAFE_FLOAT_DECIMALS)


def test_sharpe_legs_come_from_the_same_convention() -> None:
    """The defect O1 exists for: the ratio must be return/mode-consistent vol.

    Under `sum`, the return leg is `mean*periods` — so the Sharpe must equal
    `mean*periods / (std*sqrt(periods))`, which is the standard annualised Sharpe.
    Before the fix, `sum` did not exist and the single value mixed the two.
    """
    cache = _cache()
    daily = cache["close"].pct_change(fill_method=None).dropna()

    section = _build_historical_section(cache, "sum")
    # The Sharpe is computed from the two values the section PUBLISHES, so both
    # legs are `safe_float`-rounded first (R106) and the ratio inherits that. Assert
    # exactly against the same chain -- a tolerance here would hide a changed
    # convention, which is the whole point of this test.
    rounded_ret = round(float(daily.mean()) * 252.0, SAFE_FLOAT_DECIMALS)
    rounded_vol = round(float(daily.std(ddof=1)) * np.sqrt(252), SAFE_FLOAT_DECIMALS)
    assert section["sharpe_ratio"] == round(rounded_ret / rounded_vol, SAFE_FLOAT_DECIMALS)

    # And the arithmetic return is the linear annualisation, not the geometric one.
    assert section["return_annualized"] == round(float(daily.mean()) * 252.0, SAFE_FLOAT_DECIMALS)


def test_the_two_modes_actually_differ() -> None:
    """If `mode` were ignored, this test's premise would be false.

    They must differ on annualised return and on drawdown: `product` measures
    percentage-from-peak on the price series, `sum` measures the cumulated-return
    drawdown. Measured on this fixture: -0.411790 vs -0.514517.
    """
    cache = _cache()
    prod = _build_historical_section(cache, "product")
    summ = _build_historical_section(cache, "sum")

    assert prod["return_annualized"] != pytest.approx(summ["return_annualized"], rel=1e-6)
    assert prod["max_drawdown"] != pytest.approx(summ["max_drawdown"], rel=1e-6)


def test_unknown_mode_is_rejected() -> None:
    """A third spelling must not silently fall back to one of the two."""
    with pytest.raises(ValueError, match="mode must be"):
        _build_historical_section(_cache(), "geometric-ish")


# ---------------------------------------------------------------------------
# O2 — annualisation honours the pipeline frequency
# ---------------------------------------------------------------------------


def test_weekly_run_annualises_by_52_not_252() -> None:
    """The measured consequence of the bypass: a 2.2x error at weekly frequency.

    `get_vol_annualization()` is frequency-aware and already existed. Before O2,
    `profile_builder` hardcoded `252**0.5`, so a weekly run's volatility was scaled
    as if it were daily. sqrt(252/52) = 2.20.
    """
    cache = _cache()

    # `use_freq` owns the save/restore; the previous value is restored on exit.
    with use_freq("D"):
        vol_d = _build_historical_section(cache, "product")["volatility_annualized"]
    with use_freq("W"):
        vol_w = _build_historical_section(cache, "product")["volatility_annualized"]

    # Same raw std, different scaler: the ratio IS the scaler ratio.
    # Both legs are `safe_float` values, so they are rounded to 6 decimals (R106);
    # the ratio therefore carries ~1e-5 of rounding, not 1e-9. The 2.2x signal this
    # test exists for is a factor of two -- rel=1e-4 cannot hide a bypass.
    ratio = vol_d / vol_w
    expected = np.sqrt(252) / np.sqrt(52)
    assert ratio == pytest.approx(expected, rel=1e-4), (
        f"weekly annualisation did not use sqrt(52): ratio {ratio:.4f} vs {expected:.4f}"
    )
    # Pin the size of the error the old code made, so the impact is on the record.
    assert expected > 2.1, "the weekly/monthly scaling error was expected to exceed 2x"


def test_registry_is_the_only_source_of_the_annualisation_factor() -> None:
    """`freq_constants` must remain the single definition, not be duplicated again.

    Only executable code is checked: the section's docstring legitimately *mentions*
    `sqrt(252)` while explaining what was removed, and a check that flagged prose
    would be pinning the comment rather than the behaviour. (My first version of
    this test did exactly that and failed on its own docstring — a false positive
    of the same kind the repo-wide scan produced.)
    """
    import ast

    src = (_REPO_ROOT / "operator1" / "report" / "profile_builder.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "_build_historical_section"
    )

    # Check executable code only: drop docstring nodes, then unparse the rest.
    # A raw-text grep would flag the section's own docstring, which *mentions*
    # sqrt(252) while explaining what was removed -- that was the first version of
    # this test and it failed on prose, a false positive of the same kind the
    # repo-wide scan produced.
    body = [
        n for n in fn.body if not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))
    ]
    code = "\n".join(ast.unparse(n) for n in body)

    assert "get_vol_annualization()" in code
    assert "252**0.5" not in code, "a hardcoded sqrt(252) came back into the computation"
    assert "252.0" not in code, "a hardcoded 252 came back into the computation"


@pytest.mark.parametrize("freq,expected", [("D", 252), ("W", 52), ("M", 12), ("Q", 4)])
def test_periods_per_year_registry_is_frequency_aware(freq: str, expected: int) -> None:
    """Guard the registry the fix depends on."""
    assert get_periods_per_year(freq) == expected
    assert get_vol_annualization(freq) == pytest.approx(np.sqrt(expected))


# ---------------------------------------------------------------------------
# O2 — no bypass sites remain anywhere in operator1/
# ---------------------------------------------------------------------------

#: Files that legitimately contain a daily-count literal without annualising
#: volatility, or that define the registry itself. Each entry needs a reason.
_ALLOWED = {
    "operator1/freq_constants.py": "defines the registry",
    "operator1/models/monte_carlo.py": "filing-interval arithmetic, not vol scaling",
    "operator1/models/financial_health.py": "D=12.0 conversion documented in place",
    "operator1/analysis/adaptive_windows.py": "period counts, not annualisation",
    "operator1/steps/cache_handler.py": "period_days for gap statistics",
    "operator1/report/profile_builder.py": "routing through the registry (see above)",
}


def test_no_sqrt_252_bypass_remains_in_operator1() -> None:
    """The defect was 8 sites in 5 files, 0 of them importing `freq_constants`.

    This is a repo-wide guard rather than a per-file one, because the failure mode
    is a *new* site appearing in a file nobody was looking at.

    The pattern targets volatility annualisation specifically: `sqrt(252)` and the
    `252**0.5` spelling. My first version also matched any `**0.5` and flagged two
    things that are not annualisation at all -- `h_steps**0.5` (Brownian-bridge
    scaling in the drift term) and `3 - 2*(2**0.5)` (the Corwin-Schultz spread
    constant). Both are correct as written, so narrowing the pattern is the fix;
    adding them to an allowlist would have been papering over a bad scan.
    """
    pattern = re.compile(r"sqrt\(252\)|252\s*\*\*\s*0\.5")
    offenders: list[str] = []
    for path in (_REPO_ROOT / "operator1").rglob("*.py"):
        rel = path.relative_to(_REPO_ROOT).as_posix()
        if rel in _ALLOWED or "__pycache__" in rel:
            continue
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line) and not line.lstrip().startswith("#"):
                offenders.append(f"{rel}:{lineno}: {line.strip()}")

    assert not offenders, (
        "hardcoded volatility annualisation bypasses freq_constants; use "
        "get_vol_annualization() so non-daily frequencies scale correctly:\n" + "\n".join(offenders)
    )
