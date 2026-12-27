"""R106: one JSON-safe numeric coercion, and the copies must not diverge again.

`_safe_float` existed as five implementations in five files. They agreed on null
handling but disagreed on PRECISION: three rounded to six decimals, two did not, and
one of the two that did not is `profile_builder` -- the module that writes the company
profile JSON. Every numeric field it emitted carried full float repr
(`0.12345678901234568`), measured at ~40% more characters per value.
"""

from __future__ import annotations

import numpy as np

from operator1.json_safe import SAFE_FLOAT_DECIMALS, safe_float


def test_null_and_non_finite_become_none() -> None:
    """All five old copies agreed here; the contract must not change."""
    for v in (None, float("nan"), float("inf"), float("-inf"), "", "abc"):
        assert safe_float(v) is None, f"{v!r} should coerce to None"


def test_numeric_inputs_round_to_six_places() -> None:
    """The majority behaviour (3 of 5 copies) is now the only behaviour."""
    assert safe_float(1.23456789) == 1.234568
    assert safe_float("1.23456789") == 1.234568
    assert safe_float(np.float64(2.5)) == 2.5
    assert safe_float(True) == 1.0


def test_rounding_bounds_the_serialised_length() -> None:
    """The reason this matters: repr noise in the shipped profile JSON."""
    import json

    unrounded = 0.123456789012345678
    assert len(json.dumps({"x": unrounded})) > len(json.dumps({"x": safe_float(unrounded)}))


def test_decimal_places_are_configurable() -> None:
    """A caller needing raw precision can opt out rather than fork the helper."""
    assert safe_float(1.23456789, decimals=None) == 1.23456789
    assert safe_float(1.23456789, decimals=2) == 1.23
    assert SAFE_FLOAT_DECIMALS == 6


def test_every_former_copy_delegates_to_the_one_helper() -> None:
    """Five copies is what let precision drift; assert there is now one rule.

    Two of the five were NESTED functions (`main._safe_float` and
    `backtest_runner._safe_float` live inside a closure, not at module scope), so this
    checks both shapes: a module-level binding must BE the canonical function, and a
    nested one must be an assignment to it in the source.
    """
    import pathlib

    from operator1.features import options_signals
    from operator1.json_safe import safe_float as canonical
    from operator1.models import prediction_aggregator
    from operator1.report import profile_builder

    for name, mod in (
        ("prediction_aggregator", prediction_aggregator),
        ("profile_builder", profile_builder),
        ("options_signals", options_signals),
    ):
        fn = getattr(mod, "_safe_float", None)
        assert fn is canonical, f"{name}._safe_float is not the canonical helper"
        assert fn(1.23456789) == 1.234568

    for relpath in ("main.py", "backtest_runner.py"):
        src = pathlib.Path(relpath).read_text(encoding="utf-8")
        assert "_safe_float = safe_float" in src, (
            f"{relpath} defines its own _safe_float again instead of delegating"
        )
        assert "from operator1.json_safe import safe_float" in src
