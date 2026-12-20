"""Which aggregation engine runs is decided by an UNDECLARED dependency (R158).

`compute_fuzzy_protection` has two aggregation paths:

* scikit-fuzzy's Mamdani rule engine (preferred), and
* a `max()` over the three dimension scores (fallback).

Measured 2026-12-20 on one 200-day frame (sector "zzz", market_cap/GDP = 0.0005,
`lending_interest_rate` falling 5pp so the policy dimension is non-zero):

    Mamdani (networkx available):     degree 0.114 -> "unprotected"            flag 0
    fuzzy-OR fallback (as shipped):   degree 0.591 -> "moderately_protected"   flag 1

and for "utilities": 0.413 vs 0.700 (flag 0 vs 1). So the two engines do not merely
differ in precision -- they disagree on the published binary flag.

Why one runs and not the other: `scikit-fuzzy` 0.5.0 is pinned in `requirements.txt`,
but its METADATA declares **zero** `Requires-Dist` entries while its `control`
submodule imports `networkx`, which no requirements file pins. On this laptop
`import skfuzzy` succeeds and `from skfuzzy import control` raises
`ModuleNotFoundError: No module named 'networkx'`, so the fallback always runs --
and the old log line claimed "scikit-fuzzy not installed", which was false.

Not fixed by choosing an engine: that changes published numbers (rules 6-8).
These tests pin the fallback contract and the honesty of the diagnostic.
"""

from __future__ import annotations

import logging
import sys

import numpy as np
import pandas as pd

from operator1.analysis import fuzzy_protection as fp


def _frame(n: int = 200) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "market_cap": np.full(n, 5e8),
            "lending_interest_rate": np.linspace(8.0, 3.0, n),
        }
    )


def _force_fallback(monkeypatch):
    """Make `from skfuzzy import control` raise ImportError in THIS environment.

    The engine choice depends on an undeclared transitive dependency, so a test that
    reads the ambient environment would pass or fail by luck. Two steps are needed,
    and the second was learned from a CI failure:

    * `sys.modules["skfuzzy.control"] = None` blocks a fresh import;
    * but `from skfuzzy import control` FIRST looks for a `control` attribute on the
      already-imported `skfuzzy` package. On a machine WITH networkx (CI) an earlier
      test has already imported it, so the attribute exists and the from-import
      SUCCEEDS despite the None entry. Deleting the attribute closes that path.
    """
    import skfuzzy

    monkeypatch.setitem(sys.modules, "skfuzzy.control", None)
    monkeypatch.delattr(skfuzzy, "control", raising=False)


def test_the_fallback_is_the_element_wise_max_of_the_three_dimensions(monkeypatch):
    """The fallback contract, asserted rather than assumed.

    The path is forced, so this holds whether or not `networkx` is installed.
    """
    _force_fallback(monkeypatch)
    out = fp.compute_fuzzy_protection(_frame(), sector="zzz", gdp=1e12)
    s = float(out["fuzzy_sector_score"].iloc[-1])
    e = float(out["fuzzy_economic_score"].iloc[-1])
    p = float(out["fuzzy_policy_score"].iloc[-1])
    degree = float(out["fuzzy_protection_degree"].iloc[-1])
    assert degree == max(s, e, p), (
        f"fallback degree {degree} is not max({s}, {e}, {p}) = {max(s, e, p)}"
    )


def test_the_control_submodule_needs_an_undeclared_dependency():
    """`skfuzzy.control` imports networkx, which no requirements file pins.

    Stated as a fact about the installed package, not about this machine: the import
    is read from the package source, and the requirement files are checked for it.
    """
    import pathlib

    import skfuzzy

    control_rule = pathlib.Path(skfuzzy.__file__).parent / "control" / "rule.py"
    assert "import networkx" in control_rule.read_text(encoding="utf-8"), (
        "the control submodule no longer imports networkx -- re-measure R158"
    )

    repo = pathlib.Path(__file__).resolve().parents[1]
    pinned = [
        f.name
        for f in [repo / "requirements.txt", *sorted((repo / "requirements").glob("*.txt"))]
        if f.exists() and "networkx" in f.read_text(encoding="utf-8")
    ]
    assert not pinned, (
        f"networkx is now pinned in {pinned}: the fallback is no longer the only path, "
        "so the two-engine divergence in R158 must be re-measured"
    )


def test_the_diagnostic_names_the_real_error_not_a_false_install_claim(caplog, monkeypatch):
    """The old message said 'scikit-fuzzy not installed' while it WAS installed.

    Falsifiable: restoring the old wording fails the `networkx` assertion below in
    the environments where the import fails.
    """
    _force_fallback(monkeypatch)
    with caplog.at_level(logging.DEBUG, logger=fp.__name__):
        fp.compute_fuzzy_protection(_frame(10), sector="zzz", gdp=1e12)
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "not installed" not in messages, (
        "the diagnostic still claims the package is absent when it is present"
    )
    assert "Mamdani engine unavailable" in messages
    assert "ModuleNotFoundError" in messages, "the real error must be named"


def test_the_engine_choice_is_documented_at_the_decision_point():
    """The divergence must be written where a reader chooses the engine."""
    import pathlib

    source = pathlib.Path(fp.__file__).read_text(encoding="utf-8")
    assert "LEDGER R158" in source
    assert "0.114" in source and "0.591" in source, (
        "the measured divergence belongs beside the code that decides the engine"
    )
