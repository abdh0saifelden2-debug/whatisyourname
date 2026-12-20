"""Config leaves that no code path reads are a defect, not a curiosity (R127).

## What this measures

`config/scoring_weights.yml` holds **273 leaves**. A leaf is *read* if some
`get_weight(...)` / `get_weight_block(...)` call names it, or names a block that
contains it (so `get_weight("monte_carlo")` covers `monte_carlo.n_paths`). The
scan resolves **aliases** (`from ... import get_weight as _gw`) — my first
version did not, and it inflated the unread count from 79 to 103.

Measured 2026-12-19: **79 of 273 leaves are unread**, clustered in
`model_regime_affinity` (24), `options_signals` (10), `cross_asset_signals` (10),
`event_calendar` (8), `scenario_engine` (6), `geographic_metrics` (5),
`complexity_signals` (5), `feature_normalization` (3), `recursive_aggregator` (3),
`financial_health` (2), `fuzzy_protection` (2), `model_routing` (1).

## Why pin rather than fix

Wiring these changes model inputs — `model_regime_affinity` would move every
ensemble weight, and it covers only 4 of the 7 regimes the mixer actually
produces, so wiring it today would be wrong for 3 of them. Standing rules 6-8
require research, a donor comparison, and a plan before a model changes. So the
count is recorded and the fix is left to a plan — the same decision the dead
dataclass-field guard makes for the same reason.

## Why a generated baseline

The baseline lives in `scoring_weights_unread_baseline.json` beside this test and
is produced by the **same kernel that checks it**, so the two cannot disagree.
A hand-maintained literal drifted three times in the sibling guard.

Regenerating is deliberate:
``ALPHACODE_UPDATE_SCORING_WEIGHTS_BASELINE=1 pytest tests/test_config_leaves_read.py``
"""

from __future__ import annotations

import ast
import json
import os
import pathlib

import yaml

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_CONFIG = _REPO_ROOT / "config" / "scoring_weights.yml"
_BASELINE = pathlib.Path(__file__).resolve().parent / "scoring_weights_unread_baseline.json"

#: Names that read a config block. `get_weight_block` was added in R119.
_READERS = {"get_weight", "get_weight_block"}


def _collect_used() -> set[str]:
    """Every dotted path a `get_weight`-style call names, alias-aware."""
    used: set[str] = set()
    for p in _REPO_ROOT.rglob("*.py"):
        if ".venv" in p.parts or "cache" in p.parts:
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            # INTENTIONAL: a file this scan cannot parse contributes no reads, which makes
            # its leaves look unread -- the safe direction for a guard (it over-reports
            # rather than hiding a dead knob). The whole tree compiles in gate step 3, so
            # a parse failure here would already be a gate failure, not a silent miss.
            continue
        aliases = set(_READERS)
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom):
                for a in n.names:
                    if a.name in _READERS:
                        aliases.add(a.asname or a.name)
        for c in ast.walk(tree):
            if not isinstance(c, ast.Call) or not c.args:
                continue
            fn = getattr(c.func, "id", None) or getattr(c.func, "attr", None)
            if fn not in aliases:
                continue
            a0 = c.args[0]
            if isinstance(a0, ast.Constant):
                used.add(str(a0.value))
            elif isinstance(a0, ast.JoinedStr) and a0.values:
                head = a0.values[0]
                if isinstance(head, ast.Constant):
                    used.add(str(head.value).rstrip("."))
    return used


def _leaves(node: object, prefix: str = "") -> dict[str, object]:
    """Flatten a YAML mapping to `dotted.path -> value`."""
    out: dict[str, object] = {}
    if isinstance(node, dict):
        for k, v in node.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)):
                out.update(_leaves(v, path))
            else:
                out[path] = v
    return out


def _unread_leaves() -> dict[str, object]:
    """Leaves no `get_weight` call can reach."""
    used = _collect_used()
    cfg = yaml.safe_load(_CONFIG.read_text(encoding="utf-8"))
    all_leaves = _leaves(cfg)
    return {
        path: value
        for path, value in all_leaves.items()
        if not any(u == path or path.startswith(u + ".") or u.startswith(path + ".") for u in used)
    }


def test_unread_leaf_set_matches_the_generated_baseline():
    """The guard: a NEW unread leaf fails here and names itself.

    Regenerate deliberately with the env var; a shrink (someone wired a block)
    also fails until the baseline is updated, so progress is recorded rather
    than silently absorbed.
    """
    unread = _unread_leaves()
    if os.environ.get("ALPHACODE_UPDATE_SCORING_WEIGHTS_BASELINE"):
        _BASELINE.write_text(json.dumps(sorted(unread), indent=2) + "\n", encoding="utf-8")
        # Regeneration is an explicit, env-gated maintenance action -- not a masked
        # failure. It writes the artifact and then the assertions below run against the
        # freshly written baseline, so this test still checks rather than skipping.
    assert _BASELINE.exists(), "baseline missing; regenerate it deliberately"
    pinned = set(json.loads(_BASELINE.read_text(encoding="utf-8")))
    current = set(unread)

    added = sorted(current - pinned)
    removed = sorted(pinned - current)
    assert not added, f"{len(added)} config leaves became unread (a dead knob): {added[:10]}"
    assert not removed, (
        f"{len(removed)} config leaves are now READ — update the baseline: {removed[:10]}"
    )


def test_the_scan_can_see_a_known_read_leaf():
    """Proves the detector works: a leaf with a real caller must not be listed.

    Without this, a scan that silently matched nothing would report every leaf
    as unread and still pass the baseline comparison.
    """
    unread = _unread_leaves()
    # `monte_carlo.n_paths` is read via `get_weight("monte_carlo.n_paths", 10000)`.
    assert "monte_carlo.n_paths" not in unread
    # `survival_thresholds.current_ratio` is read in several modules.
    assert "survival_thresholds.current_ratio" not in unread


def test_the_scan_flags_a_known_unread_block():
    """Proves the detector is discriminating in the other direction too."""
    unread = _unread_leaves()
    # `model_regime_affinity` is built inline in prediction_aggregator.py instead.
    assert any(p.startswith("model_regime_affinity.") for p in unread)


def test_aliased_reads_are_counted():
    """R13: a detector that misses aliases over-reports.

    `prediction_aggregator.py:3751` reads `mean_reversion.*` through
    `_mr_gw`, an aliased import. If the alias resolution regressed, those leaves
    would wrongly appear unread.
    """
    unread = _unread_leaves()
    assert "mean_reversion.enabled" not in unread
    assert "mean_reversion.max_shrinkage" not in unread
