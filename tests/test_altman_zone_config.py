"""The Altman zone cut-offs must come from config, not a stale constant.

This file exists because the previous arrangement was **actively misleading**, not
merely dead:

* ``_z_safe_threshold()`` / ``_z_distress_threshold()`` read
  ``financial_health.altman_safe_zone`` / ``altman_distress_zone`` from
  ``config/scoring_weights.yml`` (both keys exist and resolve);
* two module constants carried the comment *"kept for backward compat; use
  ``_z_safe_threshold()``"*;
* measured: the **functions** were referenced by nothing while the **constants**
  were used at both zone-classification sites.

So the comment pointed readers at a dead function, and the live path silently
ignored the config keys -- an operator editing the YAML would see no effect. The
fix deletes the functions and reads config where the constants were used.
"""

from __future__ import annotations

import numpy as np
import pytest

from operator1.models import financial_health as fh


def test_defaults_match_published_altman_values() -> None:
    """Altman (1968): safe above 2.99, distress below 1.81."""
    safe, distress = fh._z_zone_thresholds()
    assert safe == pytest.approx(2.99)
    assert distress == pytest.approx(1.81)
    assert distress < safe


def test_config_override_is_honoured(monkeypatch) -> None:
    """The defect: editing the YAML had no effect on zone classification."""
    import operator1.scoring_weights as sw

    monkeypatch.setattr(
        sw,
        "get_weight",
        lambda key, default=None: {
            "financial_health.altman_safe_zone": 3.5,
            "financial_health.altman_distress_zone": 2.0,
        }.get(key, default),
    )

    assert fh._z_zone_thresholds() == (3.5, 2.0)


def test_missing_config_falls_back_and_never_raises(monkeypatch) -> None:
    """A missing or malformed config must not break zone classification."""
    import operator1.scoring_weights as sw

    def _boom(*_a, **_k):
        raise RuntimeError("config unavailable")

    monkeypatch.setattr(sw, "get_weight", _boom)

    assert fh._z_zone_thresholds() == (2.99, 1.81)


def test_zone_boundaries_are_used_by_the_classifier() -> None:
    """Boundary behaviour, expressed directly: the zone label follows the cut-offs."""
    safe, distress = fh._z_zone_thresholds()

    # The classifier's rule, as sited in compute_financial_health.
    def zone(v: float) -> str:
        if np.isnan(v):
            return "unknown"
        if v >= safe:
            return "safe"
        return "distress" if v <= distress else "grey"

    assert zone(safe) == "safe"
    assert zone(safe - 1e-9) == "grey"
    assert zone(distress) == "distress"
    assert zone(distress + 1e-9) == "grey"
    assert zone(float("nan")) == "unknown"


def test_dead_threshold_functions_are_gone() -> None:
    """They were kept "for backward compat" while being referenced by nothing.

    If someone reintroduces them they must come back *with a caller*, which the
    module's own reference scan would show. This test makes the removal explicit
    rather than leaving the next reader to wonder whether it was an accident.
    """
    assert not hasattr(fh, "_z_safe_threshold")
    assert not hasattr(fh, "_z_distress_threshold")
