"""R520: three-hundred-and-thirteenth contract -- `operator1.monitoring.model_tests.
_build_synthetic_cache`, the fixture handed to every model smoke test.

**DEFECT FOUND AND FIXED (R520): the synthetic cache handed to every smoke test
contained bars that cannot exist -- `open` outside `[low, high]` in 32 of 100
rows, which makes the Garman-Klass estimator negative.**

`_build_synthetic_cache` draws each OHLC column independently around `close`::

    "open": close + np.random.randn(n_rows) * 0.3,
    "high": close + abs(np.random.randn(n_rows) * 0.5),
    "low":  close - abs(np.random.randn(n_rows) * 0.5),

so `open` lands outside the bar. Measured on the default 100-row cache:

| check | pre-fix |
|---|---|
| `open > high` | **12** rows |
| `open < low` | **20** rows |
| rows violating `low <= open <= high` | **32 of 100** |
| Garman-Klass `gk_var < 0` rows | **7** |
| `compute_garman_klass_factor` | **2.34** (invalid bars) vs **2.45** (repaired) |

The repo states the invariant itself in `prediction_aggregator.py`:
"Enforce high >= max(open, close)" and "Enforce low <= min(open, close)". A bar
that breaks it makes `0.5*ln(H/L)^2 - (2ln2-1)*ln(C/O)^2` negative, and
`compute_garman_klass_factor` takes `sqrt` of that mean.

Fixed by clamping the bar to the invariant -- `high = max(high, open, close)`,
`low = min(low, open, close)` -- which consumes **no** randomness, so the seeded
`close`/`volume`/`open` streams are byte-identical (verified against HEAD:
`close`, `volume`, `open` all equal; exactly 12 `high` and 20 `low` rows repaired).

Pinned (clause 24 / Rattle): `requires` states `n_rows >= 1`; `ensures` states
the RULE -- for every row `low <= min(open, close)` and `high >= max(open, close)`,
`high >= low`, and `volume` is non-negative; the case table includes 100, 30 and
5-row frames (the 100-row default is the one that violates pre-fix); the last
test substitutes the pre-fix independent-draw body and REQUIRES THE CLAUSE to
refuse it.

NOT pinned here: the other synthetic columns (revenue, total_assets, ...) and the
`np.random.seed(42)` determinism (pinned by R511's test).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.monitoring import model_tests as mt

_SMALL = (5,)
_DEFAULT = (100,)
_THIRTY = (30,)


def _requires(n_rows) -> bool:
    return isinstance(n_rows, int) and n_rows >= 1


def _ensures(args, _kwargs, result) -> bool:
    """The RULE, not a shape.

    Every bar must satisfy the OHLC order: low <= min(open, close) and
    high >= max(open, close), and high >= low.
    """
    n_rows = args[0]
    if not isinstance(result, pd.DataFrame):
        return False
    if len(result) != n_rows:
        return False
    for col in ("open", "high", "low", "close", "volume"):
        if col not in result.columns:
            return False
    o = result["open"].to_numpy(dtype=float)
    h = result["high"].to_numpy(dtype=float)
    lo = result["low"].to_numpy(dtype=float)
    c = result["close"].to_numpy(dtype=float)
    if not (np.isfinite(o).all() and np.isfinite(h).all() and np.isfinite(lo).all()):
        return False
    # THE DISCRIMINATOR: the bar order must hold on every row
    if not bool((h >= o).all() and (h >= c).all()):
        return False
    if not bool((lo <= o).all() and (lo <= c).all()):
        return False
    if not bool((h >= lo).all()):
        return False
    return bool((result["volume"].to_numpy(dtype=float) >= 0).all())


_CONTRACT = Contract(
    name="_build_synthetic_cache",
    requires=_requires,
    ensures=_ensures,
    cases=(_SMALL, _THIRTY, _DEFAULT),
)


def test_the_contract_holds():
    assert _CONTRACT.check(mt._build_synthetic_cache) == 3


def test_the_default_cache_has_no_open_outside_the_bar():
    """The discriminator: pre-fix 12 rows had open > high and 20 had open < low."""
    c = mt._build_synthetic_cache()
    assert int((c["open"] > c["high"]).sum()) == 0
    assert int((c["open"] < c["low"]).sum()) == 0


def test_every_row_satisfies_the_ohlc_order():
    for n in (5, 30, 100):
        c = mt._build_synthetic_cache(n_rows=n)
        assert bool((c["high"] >= c[["open", "close"]].max(axis=1)).all())
        assert bool((c["low"] <= c[["open", "close"]].min(axis=1)).all())
        assert bool((c["high"] >= c["low"]).all())


def test_the_garman_klass_variance_is_never_negative():
    """A valid bar cannot give a negative Garman-Klass variance (pre-fix: 7 rows did)."""
    c = mt._build_synthetic_cache()
    hl = np.log(c["high"] / c["low"])
    co = np.log(c["close"] / c["open"])
    gk = 0.5 * hl**2 - (2 * np.log(2) - 1) * co**2
    assert int((gk < 0).sum()) == 0


def test_the_seeded_close_stream_is_unchanged_by_the_repair():
    """The repair consumes no randomness: close is still the seeded walk."""
    c = mt._build_synthetic_cache()
    assert abs(float(c["close"].iloc[0]) - 100.248357) < 1e-6


def test_the_contract_refuses_the_independent_draw_body():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    The broken body is the pre-fix one: open/high/low drawn independently.
    """

    def broken_body(n_rows: int = 100) -> pd.DataFrame:
        np.random.seed(42)
        dates = pd.bdate_range("2024-01-01", periods=n_rows, freq="B")
        close = 100 + np.cumsum(np.random.randn(n_rows) * 0.5)
        volume = np.random.randint(1_000_000, 10_000_000, n_rows).astype(float)
        return pd.DataFrame(
            {
                "open": close + np.random.randn(n_rows) * 0.3,
                "high": close + abs(np.random.randn(n_rows) * 0.5),
                "low": close - abs(np.random.randn(n_rows) * 0.5),
                "close": close,
                "volume": volume,
            },
            index=dates,
        )

    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted bars with open outside [low, high]")
