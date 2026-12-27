"""One JSON-safe numeric coercion (ledger R106).

WHY THIS EXISTS
---------------
`_safe_float` existed as **five separate implementations** in five files --
`backtest_runner.py`, `main.py`, `models/prediction_aggregator.py`,
`report/profile_builder.py` and `features/options_signals.py` -- and they did not
agree. Measured behaviourally on the same inputs:

| implementation | `1.23456789` |
|---|---|
| `backtest_runner` | `1.234568` (rounded) |
| `main` | `1.234568` (rounded) |
| `options_signals` | `1.234568` (rounded) |
| `prediction_aggregator` | `1.23456789` (unrounded) |
| `profile_builder` | `1.23456789` (unrounded) |

All five agreed on the edge cases (`None`, NaN, ±Inf, `""`, `"abc"` -> `None`), so
nothing was *wrong* about null handling. The divergence was in precision, and it
mattered in one specific direction: `profile_builder` writes the company profile
JSON, so every numeric field it emitted carried full float repr
(`0.12345678901234568`) instead of six decimals. Measured on a three-value sample
that is 77 characters versus 45 -- **~40% larger per value**, across dozens of
values per model section, in the one artifact that is serialised and shipped.

This is the R103 precondition again: five copies of one helper, drifting. Rather
than declaring a winner per call site, the rule is stated once here.

WHY SIX DECIMALS
----------------
Not arbitrary: three of the five existing implementations already rounded to 6, so
this is the majority behaviour rather than a new policy. Six decimals is also past
the precision of every input in this pipeline (prices to cents, ratios to ~1e-4,
volatilities to ~1e-6), so it removes repr noise without discarding signal.
"""

from __future__ import annotations

import math
from typing import Any

from operator1.rust_extension import rust_extension

#: Decimal places kept by :func:`safe_float`. See the module docstring for why.
SAFE_FLOAT_DECIMALS: int = 6


def safe_float(val: Any, *, decimals: int = SAFE_FLOAT_DECIMALS) -> float | None:
    """Coerce *val* to a JSON-safe float, or ``None`` when it is not usable.

    Returns ``None`` for ``None``, NaN, ±Inf, and anything ``float()`` rejects --
    the behaviour all five previous implementations shared.

    Rounds to *decimals* (default 6) so serialised output does not carry full float
    repr. Pass ``decimals=None`` to keep raw precision where a caller genuinely
    needs it.

    R218: the Rust port (``rust/op1_core``, ``json_safe.rs``) is the primary
    path when the extension is installed; this body is the fallback and is kept
    behaviourally identical to it (proved by the parity test).
    """
    _rust = rust_extension()
    if _rust is not None:
        return _rust.safe_float(val, decimals=decimals)

    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f if decimals is None else round(f, decimals)
