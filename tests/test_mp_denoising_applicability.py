"""MP denoising is INAPPLICABLE to the six-proxy columns — measured, not assumed (R10/F33).

The question this settles
-------------------------
`_marchenko_pastur_clean` was called once, its result discarded, and a `six_proxy_mp_cleaned = 1.0`
flag set to claim the denoising had happened. Three readings were possible:

1. "computed then discarded" (the original F08 reading) — fix by wiring the result through;
2. "an unwired improvement" — fix by applying the cleaned values to the variables;
3. "inapplicable to this data" — fix by saying so and not computing it.

**Measured: (3).** `six_proxy_*` columns are per-company scalars written with
`pd.Series(value, index=cache.index)`, i.e. broadcast down every row. On a real `ch_six` run,
**9 of 11 columns are constant**; only the two Amihud columns vary. A correlation between
constant columns is 0/0, so:

* `np.corrcoef` returns **NaN** (measured: 117 NaN entries in an 11x11 matrix);
* `eigvalsh` then raises `LinAlgError: Eigenvalues did not converge`, which the denoiser's own
  `except` swallows, returning `np.corrcoef(...)` presumably at full noise.

Denoising cannot recover signal from columns with no cross-sectional variance, so (1) and (2)
are both wrong and the honest fix is to stop computing it and state why.

Why the geometry tests use synthetic matrices
---------------------------------------------
The repository's committed cache is a US company's data, and `compute_six_proxies` early-returns
unless `market_id == "ch_six"` (measured: `computed=False, cols_added=0` for `us_sec_edgar`;
`computed=True, n_proxies=7` for `ch_six`). So the MP branch is only reachable for a Swiss
profile, and the constant-column geometry is reproduced here from the same broadcast pattern
rather than by inventing a Swiss cache.

The last three tests, however, **execute the real call-site branch** rather than reproducing its
arithmetic. Reachability does not need a Swiss *cache*: `compute_six_proxies` accepts an
`insider_source` (its only fetch) and reaches the MP block whenever the frame carries >=3
`six_proxy_*` float columns with >=10 non-null rows, so a small hand-built frame plus a Swiss
`market_id` is enough. That distinction matters: a test that re-implements the guard can pass
while the guard is broken, which is exactly what the first version of this file did.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.features.six_derived_proxies import _marchenko_pastur_clean


def _broadcast_style_matrix(rows: int = 497, n_varying: int = 2, n_constant: int = 9) -> np.ndarray:
    """A proxy matrix in the shape the real feature set produces.

    The `n_constant` columns reproduce how `six_proxy_*` scalars are actually written —
    `pd.Series(value, index=cache.index)`, an exact broadcast of a single float down the rows.
    Using pandas here rather than `np.repeat` matters: the real columns come out with a
    standard deviation of exactly `0.0` (measured), which is what makes `corrcoef` divide by
    zero. An earlier version of this fixture built them with a numpy call that left a ~1e-17
    residue and produced correlations of ±1 instead of NaN, so the premise test failed for a
    reason that had nothing to do with the code under test.
    """
    import pandas as pd

    rng = np.random.default_rng(5)
    frame = pd.DataFrame(index=range(rows))
    for i in range(n_varying):
        frame[f"vary_{i}"] = rng.normal(0.5, 0.2, size=rows)
    for i in range(n_constant):
        frame[f"const_{i}"] = pd.Series(float(rng.normal(1.0, 0.5)), index=frame.index)
    return frame.to_numpy()


def test_constant_columns_make_the_correlation_undefined() -> None:
    """The premise: a correlation matrix over broadcast scalars contains NaN.

    This is the evidence that made options (1) and (2) wrong. If it ever stops holding, the
    decision to skip MP denoising must be revisited.
    """
    m = _broadcast_style_matrix()
    # Count DISTINCT values, not `std == 0`. Measured: a broadcast constant can leave a
    # ~1e-16 residue in `std()` for SOME columns (4 of 9 read exactly 0, the rest did not),
    # while the distinct-value count is 1 for all nine. An earlier version asserted
    # `(stds == 0.0).sum() == 9` and failed on that residue -- the same trap as the
    # `np.nanstd(...) > 0` predicate, in the other direction.
    constant = sum(1 for i in range(m.shape[1]) if len(np.unique(m[:, i])) == 1)
    assert constant == 9, f"expected 9 constant columns, got {constant}"
    corr = np.corrcoef(m.T)
    assert np.isnan(corr).any(), (
        "the fixture no longer produces an undefined correlation, so the reason for skipping "
        "MP denoising has changed"
    )


def test_the_real_feature_set_is_mostly_constant() -> None:
    """Only the varying columns could ever support a correlation-based method.

    Measured on the real cache: 9 of 11 constant, 2 varying (the Amihud pair). `n_varying < 3`
    is the threshold the call site now checks, and the reason it is 3 and not 2 is that a
    2x2 correlation matrix cannot be decomposed into a meaningful noise band.
    """
    m = _broadcast_style_matrix()
    # Count DISTINCT values, not `std > 0`. My first version used `np.nanstd(...) > 0`, which
    # is fragile: on a 2-D axis reduction a constant column can report a residue of ~1e-17
    # rather than exactly 0, so the predicate counted 11 "varying" columns out of 11. The
    # production check is `nunique(dropna=True) > 1`, an exact integer comparison, and the test
    # must use the same rule it is pinning.
    varying = sum(1 for i in range(m.shape[1]) if len(np.unique(m[:, i])) > 1)
    assert varying == 2, f"expected the 2 varying columns, found {varying}"
    assert varying < 3, "the call site's guard is `_varying < 3`; the fixture must trip it"


def test_denoiser_swallows_the_eigenvalue_failure() -> None:
    """`_marchenko_pastur_clean` does not raise on the NaN matrix — it returns *something*.

    That silent fallback is why the defect was invisible: the caller received an `(N, N)` array
    and logged its shape as a success, while the eigenvalues had failed to converge.
    """
    m = _broadcast_style_matrix()
    out = _marchenko_pastur_clean(m)
    assert out.shape == (m.shape[1], m.shape[1]), (
        f"expected an (N,N) fallback, got {out.shape}; the caller's shape assertion depended "
        "on this"
    )


def test_denoiser_handles_a_fully_varying_matrix() -> None:
    """The positive control: with real variation the issue is the *output shape*, not failure.

    `_marchenko_pastur_clean` takes a `(T, N)` value matrix but returns an `(N, N)`
    **correlation**. There is no inverse map from a denoised correlation back to the series
    without a factor model, which is the second half of why wiring it into the variables is not
    possible at that call site.
    """
    rng = np.random.default_rng(0)
    m = rng.normal(size=(300, 6))  # every column varies
    out = _marchenko_pastur_clean(m)
    assert out.shape == (6, 6), f"expected an (N,N) correlation, got {out.shape}"
    # and it is a correlation-like object: unit diagonal, symmetric, within [-1, 1]
    assert np.allclose(np.diag(out), 1.0, atol=1e-6)
    assert np.allclose(out, out.T, atol=1e-6)
    assert np.abs(out).max() <= 1.0 + 1e-6


def test_the_shape_is_inconsistent_between_branches() -> None:
    """The documented two-shape defect: `(T,N)` from the early exit, `(N,N)` from the fitted path.

    Pinned so a reader meets the inconsistency as a test rather than discovering it by
    silently receiving the wrong shape.
    """
    tiny = np.random.default_rng(1).normal(size=(2, 4))  # T < 3 -> early exit
    assert _marchenko_pastur_clean(tiny).shape == (2, 4), "the early exit returns the (T,N) input"
    big = np.random.default_rng(2).normal(size=(200, 5))
    assert _marchenko_pastur_clean(big).shape == (5, 5), "the fitted path returns an (N,N) corr"


@pytest.mark.parametrize("n_varying", [0, 1, 2])
def test_a_matrix_below_the_variation_threshold_is_what_the_call_site_skips(n_varying: int) -> None:
    """The call site skips when fewer than 3 columns vary; these are exactly those cases."""
    m = _broadcast_style_matrix(rows=60, n_varying=n_varying, n_constant=9 - n_varying)
    varying = sum(1 for i in range(m.shape[1]) if len(np.unique(m[:, i])) > 1)
    assert varying == n_varying
    assert varying < 3, "the guard skipped this case"


# ---------------------------------------------------------------------------
# The CALL-SITE branch itself, executed (not re-implemented)
# ---------------------------------------------------------------------------
#
# `test_a_matrix_below_the_variation_threshold_is_what_the_call_site_skips` above reproduces the
# guard's arithmetic on a synthetic matrix. That is weaker than it looks: it can pass while the
# real branch is broken, because it never runs it. The tests below drive
# `compute_six_proxies` itself to the branch, which is possible without a Swiss cache or network
# access: the function accepts an `insider_source` (its only fetch) and reaches the MP block
# whenever the frame carries >=3 `six_proxy_*` float columns with >=10 non-null rows.


def _mp_reachable_frame(rows: int = 60, n_proxy: int = 4) -> pd.DataFrame:
    """A frame that reaches the MP block: a Swiss round of inputs with constant proxy columns.

    `close` and `date` are supplied because the earlier proxies read them; the `six_proxy_*`
    columns are the ones the MP guard inspects, and they are constant on purpose -- that is the
    real geometry being reproduced.
    """
    idx = pd.RangeIndex(rows)
    return pd.DataFrame(
        {
            "close": pd.Series(np.linspace(100.0, 110.0, rows), index=idx),
            "date": pd.date_range("2024-01-01", periods=rows, freq="D"),
            **{f"six_proxy_c{i}": pd.Series(float(i), index=idx) for i in range(n_proxy)},
        }
    )


def _capture_six_proxy_logs(monkeypatch, frame: pd.DataFrame) -> list[str]:
    """Run the real function with a Swiss profile and return its log messages."""
    import logging

    from operator1.features import six_derived_proxies as sp

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Capture()
    handler.setLevel(logging.DEBUG)
    log = logging.getLogger(sp.__name__)
    log.addHandler(handler)
    old_level = log.level
    log.setLevel(logging.DEBUG)
    try:
        # `insider_source=[]` removes the only network call; the market gate is what makes the
        # MP block reachable at all.
        sp.compute_six_proxies(
            frame, {"market_id": "ch_six", "isin": "CH0000000001"}, insider_source=[]
        )
    finally:
        log.removeHandler(handler)
        log.setLevel(old_level)
    return [r.getMessage() for r in records]


def test_the_real_call_site_reports_the_skip_with_its_count(monkeypatch) -> None:
    """R33 shipped "report the skip with the count"; this executes that report.

    Before this test, the shipped message had **no** test: the file's other skip test measured a
    synthetic matrix, so the branch that actually runs in production was uncovered.
    """
    messages = _capture_six_proxy_logs(monkeypatch, _mp_reachable_frame())
    skipped = [m for m in messages if "MP denoising skipped" in m]
    assert skipped, f"the MP skip was not reported; messages seen: {messages[-5:]}"
    assert "0 of 11" in skipped[0], f"the count is missing from the report: {skipped[0]}"


def test_the_call_site_does_not_compute_a_matrix_when_nothing_varies(monkeypatch) -> None:
    """The point of the fix: no meaningless NxN computation on a constant feature set."""
    messages = _capture_six_proxy_logs(monkeypatch, _mp_reachable_frame())
    assert not [m for m in messages if "MP denoising evaluated" in m], (
        "the denoiser ran on constant columns; it should have been skipped"
    )


def test_the_call_site_still_evaluates_when_the_columns_do_vary(monkeypatch) -> None:
    """The guard must not be a blanket switch-off: with varying columns the denoiser runs.

    Without this, the previous test would also pass if the branch were deleted outright.
    """
    rows = 60
    idx = pd.RangeIndex(rows)
    rng = np.random.default_rng(7)
    frame = pd.DataFrame(
        {
            "close": pd.Series(np.linspace(100.0, 110.0, rows), index=idx),
            "date": pd.date_range("2024-01-01", periods=rows, freq="D"),
            **{f"six_proxy_v{i}": pd.Series(rng.normal(size=rows), index=idx) for i in range(4)},
        }
    )
    messages = _capture_six_proxy_logs(monkeypatch, frame)
    assert [m for m in messages if "MP denoising evaluated" in m], (
        "varying columns must reach the denoiser; otherwise the skip guard is a switch-off"
    )
    assert not [m for m in messages if "MP denoising skipped" in m]
