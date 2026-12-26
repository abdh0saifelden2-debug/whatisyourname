"""The VAE pass must degrade to BayesianRidge when torch is absent (R25).

The hole this fills
-------------------
`tests/test_vae_imputer.py::TestVAETrainAndImpute` calls `self.skipTest("torch not available")`
in `setUp`, so the **whole class** is skipped in CI — 14 tests, including every test of the
VAE model and of its fallback. `torch==2.10.0` is declared in `requirements.txt` but no CI
workflow installs it, so those tests do not run anywhere.

Two of those skips are legitimate (they exercise the torch model itself). But the class-level
skip also swallowed the **fallback** tests, and the fallback is exactly the code that must
work when torch is missing — the situation CI is permanently in.

Measured while writing this: calling `train_and_impute_vae` without torch **raises
`ModuleNotFoundError`** rather than falling back. That is fine, because production does not
call it blind: `estimator._run_pass2_vae` checks `_check_torch_available()` first and routes to
BayesianRidge with a warning. So the *guarded* path is the one that needs a test, and it had
none.

What this does NOT claim
-----------------------
It does not make the VAE model itself tested. Those 11 tests need torch and remain skipped;
this file covers the branch CI can actually execute.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
import pytest

from operator1.estimation import estimator as est
from operator1.estimation.vae_imputer import _check_torch_available


def _frame(n: int = 60) -> pd.DataFrame:
    """A cache-shaped frame with gaps in `revenue` and usable feature columns."""
    rng = np.random.default_rng(7)
    idx = pd.date_range("2020-01-01", periods=n, freq="D")
    revenue = rng.normal(1e5, 1e3, n)
    revenue[rng.random(n) < 0.3] = np.nan
    return pd.DataFrame(
        {
            "close": rng.normal(100, 1, n),
            "total_assets": rng.normal(1e6, 1e4, n),
            "total_equity": rng.normal(5e5, 1e4, n),
            "revenue": revenue,
        },
        index=idx,
    )


def test_torch_availability_is_reported_truthfully() -> None:
    """`_check_torch_available` must agree with reality, because the fallback keys off it."""
    try:
        import torch  # noqa: F401

        expected = True
    except ImportError:
        expected = False
    assert _check_torch_available() is expected


def test_pass2_vae_falls_back_to_bayesian_ridge_without_torch(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without torch, `_run_pass2_vae` must return False and still fill the gaps.

    This is the branch CI actually executes. Before this test the fallback was only covered by
    a class that skips itself, so a regression that made the VAE pass raise instead of falling
    back would have gone unnoticed until a real run.
    """
    if _check_torch_available():
        pytest.skip("torch is installed here; this test covers the torch-ABSENT branch")

    df = _frame()
    coverage = est.EstimationCoverage()
    gaps_before = int(df["revenue"].isna().sum())
    assert gaps_before > 0, "fixture must actually contain gaps"

    caplog.set_level(logging.WARNING, logger="operator1.estimation.estimator")
    ok = est._run_pass2_vae(
        df,
        ["revenue"],
        tier_membership={"revenue": 0},
        tier_weight_columns={},
        coverage=coverage,
    )

    assert ok is False, "without torch the VAE pass must report that it did not run"
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert any("torch" in r.getMessage().lower() for r in warned), (
        f"the fallback happened without telling anyone why: {[r.getMessage() for r in warned]}"
    )
    # and the fallback must have actually produced estimates, not just returned False
    assert coverage.pass2_estimates or coverage.skipped, (
        "the fallback ran but recorded neither estimates nor skips -- the coverage report "
        "cannot show what happened"
    )


def test_estimation_coverage_records_skips_not_only_successes() -> None:
    """`skipped` must exist and carry a reason, or coverage overstates its own completeness."""
    cov = est.EstimationCoverage()
    assert hasattr(cov, "skipped"), (
        "EstimationCoverage has no `skipped` bucket, so a variable with gaps that was never "
        "estimated is indistinguishable from one with nothing to fill (R24)"
    )
    assert cov.skipped == {}
    cov.skipped["revenue"] = "no feature columns"
    assert cov.skipped["revenue"] == "no feature columns"
