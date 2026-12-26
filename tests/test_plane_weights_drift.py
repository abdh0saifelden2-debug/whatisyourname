"""The plane-weight config and the live literal table drifted apart (R153).

The dashboard renders `config/scoring_weights.yml`'s `plane_weights` block as editable
fields, but the live plane weighting is `model_synergies.compute_plane_aware_weights`,
which uses its own module-level `_PLANE_WEIGHT_ADJUSTMENTS` table and never reads the
config. Measured: four of five planes agree exactly; the finance plane's `dtw_analogs`
is **1.0** in the YAML and **0.9** in the code.

This test does NOT force them to agree — which value is intended is a model decision
(rules 6-8), and picking one silently would move every normalised plane weight. It pins
the drift so it cannot grow unnoticed, and names every disagreement it finds.
"""

from __future__ import annotations

import pathlib

import yaml

_REPO = pathlib.Path(__file__).resolve().parent.parent
_CONFIG = _REPO / "config" / "scoring_weights.yml"

#: The disagreements present when this test was written. A NEW one must be added here
#: deliberately, so growth is a decision rather than an accident.
_KNOWN_DRIFT = {("finance", "dtw_analogs")}


def _yaml_planes() -> dict[str, dict[str, float]]:
    cfg = yaml.safe_load(_CONFIG.read_text(encoding="utf-8"))
    return cfg.get("plane_weights", {}) or {}


def _drift() -> set[tuple[str, str]]:
    """(plane, model) pairs where the YAML value disagrees with the live table."""
    from operator1.models.model_synergies import _PLANE_WEIGHT_ADJUSTMENTS

    out: set[tuple[str, str]] = set()
    for plane, yaml_models in _yaml_planes().items():
        code_models = _PLANE_WEIGHT_ADJUSTMENTS.get(plane, {})
        for model, yaml_val in yaml_models.items():
            # A model the code omits is implicitly 1.0 (no adjustment).
            code_val = float(code_models.get(model, 1.0))
            if abs(float(yaml_val) - code_val) > 1e-9:
                out.add((plane, model))
    return out


def test_plane_weight_drift_has_not_grown():
    """No NEW disagreement between the dashboard's config and the running code."""
    drift = _drift()
    new = drift - _KNOWN_DRIFT
    assert not new, (
        f"new plane-weight drift: {sorted(new)} — the dashboard is showing a value the "
        "code does not use; add it to _KNOWN_DRIFT only after deciding which is intended"
    )


def test_the_known_drift_is_still_present():
    """If this fails, someone reconciled it — remove the entry from _KNOWN_DRIFT."""
    assert _drift() >= _KNOWN_DRIFT, (
        "the known finance/dtw_analogs drift is gone; update _KNOWN_DRIFT to empty"
    )


def test_the_live_table_is_what_runs_not_the_config():
    """The finding itself: `compute_plane_aware_weights` ignores the config block."""
    from operator1.models.model_synergies import compute_plane_aware_weights

    finance = compute_plane_aware_weights("finance")
    assert finance, "plane weighting returned nothing"
    # 0.9 normalised is ~0.789; if the config's 1.0 were honoured it would be ~0.870.
    assert 0.75 < finance["dtw_analogs"] < 0.82, (
        "dtw_analogs' normalised weight moved — the config may now be wired, or the "
        "literal table changed"
    )
