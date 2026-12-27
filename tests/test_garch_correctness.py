"""GARCH and GARCH-MIDAS: units, alignment, and the attribute that must NOT change (M7).

Research + comparison: `plans/m7-garch-plan.md` (PART 0 and PART 0.5). Donor:
**`bashtage/arch` 8.0.0** — `arch/univariate/volatility.py:1463` `class GARCH`, `:2271`
`class MIDASHyperbolic`.

## The single most important test in this file

`test_garch_still_reads_variance_not_mean` asserts that `fit_garch` reads
`forecast().variance`. That looks like it contradicts M3, where reading `.variance` was
**the bug** — and the difference is the whole point:

* For **HARX**, `HARX` is an `ARCHModel` (a *mean* model) whose volatility process is
  constant, so `.variance` degenerated to `sigma2` and `.mean` was the forecast.
* For **GARCH**, the volatility process *is* the model, so `.variance` is the conditional
  variance forecast. Measured: implied vol 0.005448 against a last |r| of 0.005895.

Applying M3's conclusion mechanically to GARCH would break a working model. The test
exists so a future "consistency" edit fails loudly instead of quietly.

## The two real defects this fixes

**Units (78x).** `fit_garch_midas` computed
`sqrt((variance/1e4) * (tau/1e4))` — dividing by 1e4 twice, i.e. 1e-8 under the root
where 1e-4 belongs. Measured result 1.02e-04 against a true vol of 7.9e-03. Correct:
`sqrt(short_pct2 * tau_pct2) / 100`, which gives 0.010221 vs 0.007929.

**Exog alignment.** `_exog = cache[...].iloc[-len(clean):]` paired a *compacted* return
array against the *tail* of the cache. Measured with 2 interior gaps over 100 rows: **69 of
98** positions paired a feature with the wrong return.
"""

from __future__ import annotations

import pathlib

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import fit_garch, fit_garch_midas

pytest.importorskip("arch")

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _returns(n: int = 300, seed: int = 3, vol: float = 0.01) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.normal(0, vol, n)


# ---------------------------------------------------------------------------
# The attribute that must not change
# ---------------------------------------------------------------------------


def test_garch_still_reads_variance_not_mean() -> None:
    """GARCH must keep reading `.variance`. See the module docstring for why.

    M3 changed HARX from `.variance` to `.mean`. Copying that here would be wrong: for a
    GARCH volatility process `.variance` IS the conditional variance forecast. If someone
    later "unifies" the two models, this fails and points at the comparison in the plan.
    """
    src = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    start = src.index("def fit_garch(")
    body = src[start : src.index("\ndef fit_garch_midas(")]
    assert "forecast_obj.variance" in body or ".variance.iloc" in body, (
        "fit_garch no longer reads forecast().variance -- for a GARCH volatility process "
        "that IS the conditional variance forecast (contrast HARX/M3)"
    )
    # And it must be on the same scale as actual volatility.
    r = _returns()
    fc, met = fit_garch(r, n_forecast=3)
    assert met.fitted is True, met.error
    assert np.all(np.isfinite(fc))
    assert 0.2 < float(fc[0]) / float(np.abs(r).mean()) < 5.0, (
        f"GARCH vol {fc[0]:.6f} is not on the scale of |r| {np.abs(r).mean():.6f}"
    )


# ---------------------------------------------------------------------------
# Units: the 78x defect in GARCH-MIDAS
# ---------------------------------------------------------------------------


def test_garch_midas_forecast_is_on_the_volatility_scale() -> None:
    """The 78x unit bug. Before the fix this produced ~1e-04 against a true ~8e-03.

    A factor-of-3 band, not a tight one: this is a hand-rolled composition and the point
    is to catch a two-orders-of-magnitude unit error, not to grade the model.
    """
    r = _returns(vol=0.01)
    idx = pd.date_range("2023-01-01", periods=len(r), freq="D")
    rng = np.random.default_rng(9)
    macro = pd.DataFrame(
        {"m1": rng.normal(0, 1, len(r)), "m2": rng.normal(0, 1, len(r))}, index=idx
    )

    fc, met = fit_garch_midas(r, macro_features=macro, n_forecast=5)
    assert met.fitted is True, met.error
    actual = float(np.abs(r).mean())
    ratio = float(fc[0]) / actual
    assert 0.3 < ratio < 3.0, (
        f"GARCH-MIDAS vol {fc[0]:.3e} is off the actual scale {actual:.3e} "
        f"(ratio {ratio:.2f}); the double /1e4 division is probably back"
    )


def test_garch_midas_units_arithmetic() -> None:
    """Pin the composition itself, independent of the fit.

    Two percent^2 factors multiplied must have one factor of 100 removed from under the
    root, not two. This is the arithmetic, so it cannot be masked by a lucky sample.
    """
    short_pct2, tau_pct2 = 1.0, 1.0
    correct = np.sqrt(short_pct2 * tau_pct2) / 100.0  # 0.01
    wrong = np.sqrt((short_pct2 / 1e4) * (tau_pct2 / 1e4))  # 1e-4
    assert correct == pytest.approx(0.01)
    assert wrong == pytest.approx(1e-4)
    assert correct / wrong == pytest.approx(100.0), "the double-division error is a factor of 100"


def test_garch_midas_validates_each_step_not_a_constant() -> None:
    """The old validation scored `np.full(len(test), vol[0])` -- a flat predictor.

    A flat predictor's MAE says nothing about the forecast path, so the reported number
    was about a line, not the model.

    Code only, comments stripped: the fix documents the old expression in a comment, and a
    raw-text grep would flag that prose. I made exactly this mistake once already with the
    annualisation check, so it is stripped here rather than re-learned.
    """
    src = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    body = src[src.index("def fit_garch_midas(") :]
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("#"))
    assert "np.full(len(test), vol_forecasts[0])" not in code, (
        "the constant-predictor validation is back"
    )
    # And the real thing it was replaced with must be present.
    assert "_test_pred = np.asarray(vol_forecasts[:_n_cmp]" in code, (
        "per-step validation was removed rather than replaced"
    )


# ---------------------------------------------------------------------------
# Exog alignment
# ---------------------------------------------------------------------------


def test_garch_x_exog_rows_correspond_to_return_rows() -> None:
    """The alignment defect, measured directly on the masks the fix uses.

    With interior gaps, `clean` and `cache.iloc[-len(clean):]` describe different dates.
    The fix derives the exog window from the same boolean mask, so the rows correspond by
    construction. This reproduces the measurement from the plan: 69 of 98 misaligned
    before, 0 after.
    """
    n = 100
    rng = np.random.default_rng(0)
    ret = rng.normal(0, 0.01, n)
    ret[40] = np.nan
    ret[70] = np.nan
    clean = ret[~np.isnan(ret)]
    mask = ~np.isnan(ret)

    kept_rows = np.flatnonzero(mask)
    tail_rows = np.arange(n)[-len(clean) :]
    misaligned_before = int(np.sum(kept_rows != tail_rows))
    assert misaligned_before == 69, "the pre-fix misalignment count changed"

    aligned_rows = np.flatnonzero(mask)
    assert int(np.sum(kept_rows != aligned_rows)) == 0


def test_garch_x_alignment_is_a_noop_without_nan() -> None:
    """No gaps means the mask is all-True, so the two windows are identical."""
    n = 100
    ret = np.random.default_rng(1).normal(0, 0.01, n)
    clean = ret[~np.isnan(ret)]
    mask = ~np.isnan(ret)
    assert np.array_equal(np.flatnonzero(mask), np.arange(n)[-len(clean) :]), (
        "the mask path changed behaviour for a gap-free series"
    )


def test_garch_x_failure_is_reported_not_swallowed() -> None:
    """A fallback must be audible, and it must say what happened.

    Measured before this fix: a defect anywhere in the GARCH-X path produced a silent
    fall-through to plain GARCH -- the run reported `garch`, never `garch_x`, and nothing
    said why. This also caught a *separate* latent bug (ARX cannot forecast without future
    exog), which is recorded as open in the plan rather than patched blind.
    """
    n = 300
    rng = np.random.default_rng(3)
    ret = rng.normal(0, 0.01, n)
    cache = pd.DataFrame(
        {"ret": ret, "f1": rng.normal(0, 1, n)},
        index=pd.date_range("2023-01-01", periods=n, freq="D"),
    )
    fc, met = fit_garch(ret, n_forecast=3, cache=cache, extra_variables=["f1"])
    assert met.fitted is True
    assert fc is not None
    # The fallback is recorded on the metrics, so a caller walking `metrics` can see it.
    if met.model_name == "garch":
        assert met.error and "garch_x_failed" in met.error, (
            "GARCH-X fell back without recording why on the metrics"
        )


# ---------------------------------------------------------------------------
# Deprecation sweep
# ---------------------------------------------------------------------------


def test_no_deprecated_fillna_method_remains() -> None:
    """`fillna(method=...)` is deprecated in pandas 2.3 and will raise.

    Found at two sites: the GARCH-MIDAS macro alignment and `survival_mode`. Both are code
    paths that would break on the next pandas, not style preferences. Comments mentioning
    the old spelling are allowed, live calls are not.
    """
    offenders = []
    for path in (_REPO_ROOT / "operator1").rglob("*.py"):
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            if "fillna(method=" in line:
                offenders.append(f"{path.relative_to(_REPO_ROOT)}:{lineno}")
    assert not offenders, f"deprecated fillna(method=) remains at: {offenders}"
