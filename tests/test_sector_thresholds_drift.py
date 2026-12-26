"""A dead duplicate of the sector-threshold table, and it has drifted (R177).

`operator1/models/monte_carlo.py` carries `SECTOR_SURVIVAL_OVERRIDES` (line 222) and
`get_sector_aware_thresholds` (line 241, 0 callers). That is a **second copy** of the
sector overrides the live config owns in
`config/scoring_weights.yml` -> `survival_thresholds.sector_overrides`, applied by
`ThresholdRegistry._compose` (threshold_registry.py:172-185).

Measured value for value:

    technology            dead table: debt_to_equity_abs 5.0   YAML: debt_to_equity 4.0
    communication ...     dead table: 5.0                    YAML: (absent -> base 3.0)

The live registry returns **4.0** for technology, so the dead table holds the wrong
number. **The key SHAPE differs too:** the dead table uses space-separated sector names
(`communication services`), the YAML uses underscores (`communication_services`), so a
lookup against either misses the other.

This test does NOT force them to agree -- honouring the dead table would move the
technology survival threshold from 4.0 to 5.0, which is a survival-trigger behaviour
change (rules 6-8). It pins the drift so a NEW disagreement cannot appear unnoticed,
and names every one it finds, exactly as `test_plane_weights_drift.py` does for R153.
"""

from __future__ import annotations

import pathlib

import yaml

_REPO = pathlib.Path(__file__).resolve().parent.parent
_CONFIG = _REPO / "config" / "scoring_weights.yml"

#: The disagreements present when this test was written. A NEW one must be added here
#: deliberately, so the drift can only grow on purpose.
_KNOWN_DRIFT = {("technology", "debt_to_equity")}


def _yaml_sector_overrides() -> dict:
    cfg = yaml.safe_load(_CONFIG.read_text(encoding="utf-8"))
    return (cfg.get("survival_thresholds", {}) or {}).get("sector_overrides", {}) or {}


def _dead_table() -> dict:
    from operator1.models.monte_carlo import SECTOR_SURVIVAL_OVERRIDES

    return SECTOR_SURVIVAL_OVERRIDES


def _drift() -> set[tuple[str, str]]:
    """(sector, field) pairs where the dead table disagrees with the live YAML.

    Names are normalised to underscores so a key-shape difference is not itself counted
    as a value drift -- the shape problem is asserted separately below.
    """
    out: set[tuple[str, str]] = set()
    for sector, overrides in _dead_table().items():
        key = sector.replace(" ", "_")
        yaml_over = _yaml_sector_overrides().get(key)
        if not yaml_over:
            continue  # no YAML entry: nothing to compare, the shapes are asserted apart
        for field, value in overrides.items():
            # The dead table stores ("lt", x) / ("gt", x) tuples; the YAML stores x.
            dead_val = value[1] if isinstance(value, tuple) else value
            dead_field = field.replace("_abs", "")  # debt_to_equity_abs -> debt_to_equity
            if dead_field in yaml_over and float(yaml_over[dead_field]) != float(dead_val):
                out.add((key, dead_field))
    return out


def test_the_known_drift_is_still_present() -> None:
    """The recorded disagreement: technology debt/equity 5.0 (dead) vs 4.0 (live)."""
    drift = _drift()
    assert drift >= _KNOWN_DRIFT, (
        f"the recorded drift is gone: {_KNOWN_DRIFT - drift}. If someone reconciled the "
        "dead table, update R177 -- and the behaviour changed, which needs a plan."
    )
    assert drift == _KNOWN_DRIFT, (
        f"NEW sector-threshold drift appeared: {drift - _KNOWN_DRIFT}. Add it deliberately "
        "or reconcile the table (that is a survival-trigger change, rules 6-8)."
    )


def test_the_live_registry_uses_the_yaml_value_not_the_dead_table() -> None:
    """Which of the two copies actually runs -- asserted, so the drift is not academic."""
    from operator1.analysis.threshold_registry import ThresholdRegistry
    from operator1.scoring_weights import get_scoring_weights

    reg = ThresholdRegistry(base_config=get_scoring_weights(), sector="technology")
    dead = _dead_table()["technology"]["debt_to_equity_abs"][1]
    assert float(reg.survival.debt_to_equity_abs_gt) == 4.0
    assert dead == 5.0, "the dead table's value moved; re-measure R177"


def test_the_two_tables_use_different_key_shapes() -> None:
    """Space-separated in the dead table, underscored in the YAML.

    NOTE the shapes are not *entirely* disjoint: single-word sectors (`technology`)
    are spelled identically in both, so a set intersection is non-empty. The mismatch
    is the multi-word ones -- `communication services` vs `communication_services` --
    so the test asserts that ONE name differs between the two tables.
    """
    dead_keys = set(_dead_table())
    yaml_keys = set(_yaml_sector_overrides())
    assert "communication services" in dead_keys, "dead table key shape changed"
    assert "communication_services" in yaml_keys, "YAML key shape changed"
    assert "communication services" not in yaml_keys, "the shapes now agree"
    dead_norm = {k.replace(" ", "_") for k in dead_keys}
    assert "communication_services" in dead_norm, (
        "normalising the dead table's keys no longer reaches the YAML's spelling"
    )


def test_the_reader_function_has_no_caller() -> None:
    """RECORDED: `get_sector_aware_thresholds` is unreferenced.

    If it gains a caller, the dead table starts mattering and the drift above becomes a
    live behaviour difference.
    """
    import subprocess

    result = subprocess.run(
        [
            "grep",
            "-rn",
            "get_sector_aware_thresholds",
            "--include=*.py",
            str(_REPO / "operator1"),
            str(_REPO / "main.py"),
            str(_REPO / "backtest_runner.py"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    calls = [
        line for line in result.stdout.splitlines() if "def get_sector_aware_thresholds" not in line
    ]
    assert not calls, f"get_sector_aware_thresholds now has callers: {calls}"
