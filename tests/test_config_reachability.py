"""Every config file must actually be loaded (F18).

Found by the F18 triage (`plans/f18-config-leaf-triage.md`): `config/country_survival_rules.yml`
was never loaded, and its own header claimed

    # These thresholds are loaded by operator1/analysis/survival_mode.py

while that module loads `country_protection_rules.yml` instead (`survival_mode.py:781`, and its
module docstring says so). So the file documented a wiring that did not exist — the same defect
class as F09/F11/F24: a declaration nothing enforces.

Deleting it blind would have been wrong too: four thresholds existed only there
(`extreme_policy_rate` plus three `proxy_triggers`). They were moved into
`country_protection_rules.yml` under `country_survival_secondary` before the file was removed.

This test makes the general defect mechanical: a YAML file under `config/` that no code path
loads is a failure, not a curiosity.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_CONFIG_DIR = _REPO_ROOT / "config"

#: Config files read by something other than `load_config`/`load_cfg`. Each entry must name the
#: loader, because "it is exempt" without a reason is how a dead file survives.
_NON_LOAD_CONFIG_READERS: dict[str, str] = {
    "field_registry.yml": "operator1/types.py::_load_field_registry builds the path directly",
    "market_benchmarks.yml": "operator1/clients/ohlcv_provider.py builds the path directly",
    "hedge_fund_weights.yml": "operator1/scoring_weights.py::get_hedge_fund_weights",
    "scoring_weights.yml": "operator1/scoring_weights.py reads it via ThresholdRegistry",
    "ticker_suffixes.yml": ("operator1/clients/ticker_resolver.py builds _CONFIG_PATH directly"),
    # (moved to _KNOWN_DEAD below -- a dead file is not a loader exemption, and my first
    # version conflated the two, which the exemption-validator correctly rejected.)
    #
    #
    # `canonical_fields.yml` (677 lines, 99 fields with category/source/mode/formula/tier
    # metadata) is never loaded: `grep -rn canonical_fields` finds only two COMMENTS in
    # canonical_translator.py, and the translator hardcodes its field list instead.
    #
    # Deleting it was the obvious move, and it is wrong: `field_registry.yml` -- the file that
    # IS loaded -- carries DIFFERENT metadata (aliases/statement_type/variable_type/tier for 37
    # fields) and does not include fields canonical_fields has (e.g. `isin`). So the 677 lines
    # are unreferenced but not redundant, which is a decision for the owner, not a cleanup.
    # See plans/f18-config-leaf-triage.md.
}

#: Config files that NO code path loads and that hold data nothing else duplicates. Recorded so
#: the dead-file test passes honestly instead of being exempted as if it were wired up. Each
#: needs an owner decision: wire it, delete it, or fold it into the live file.
_KNOWN_DEAD: dict[str, str] = {
    "canonical_fields.yml": (
        "677 lines / 99 field-metadata entries (category, source, mode, formula, tier). Never "
        "loaded: `grep -rn canonical_fields` finds only two COMMENTS in canonical_translator.py, "
        "which hardcodes its field list instead. NOT deleted because field_registry.yml -- the "
        "file that IS loaded -- carries different metadata (aliases/statement_type/"
        "variable_type/tier for 37 fields) and lacks fields canonical_fields has (e.g. `isin`). "
        "Unreferenced but not redundant. See plans/f18-config-leaf-triage.md."
    ),
}


def _config_names() -> set[str]:
    return {p.stem for p in _CONFIG_DIR.glob("*.yml")}


def _string_literals() -> set[str]:
    """Every string literal anywhere in our Python, as a cheap 'is this name mentioned' set."""
    literals: set[str] = set()
    roots = [_REPO_ROOT / "operator1", _REPO_ROOT / "main.py", _REPO_ROOT / "backtest_runner.py"]
    files: list[pathlib.Path] = []
    for root in roots:
        if root.is_file():
            files.append(root)
        elif root.is_dir():
            files.extend(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)
    for path in files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        # INTENTIONAL:  repo-wide scan: a file that does not parse is excluded from the literal set
        # crashing the scan. A genuinely unparseable file is caught by ruff/compileall, not here.
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                literals.add(node.value)
    return literals


def test_every_config_file_is_referenced_by_code() -> None:
    """A config file no code names is dead config.

    Falsified when a YAML file exists under `config/` and its stem appears nowhere in our
    Python — which is exactly the state `country_survival_rules.yml` was in.
    """
    literals = _string_literals()
    orphans = []
    for name in sorted(_config_names()):
        # `_config_names()` yields stems, the exemption map is keyed by filename. My first
        # version compared a stem against "x.yml" keys, so every exemption silently missed and
        # five correctly-exempt files were reported as orphans.
        if name in _NON_LOAD_CONFIG_READERS or f"{name}.yml" in _NON_LOAD_CONFIG_READERS:
            continue
        if f"{name}.yml" in _KNOWN_DEAD:
            continue
        if name not in literals:
            orphans.append(name)

    assert not orphans, (
        "config file(s) never referenced by code:\n"
        + "\n".join(f"  config/{n}.yml" for n in orphans)
        + "\nEither wire it up, delete it, or add it to _NON_LOAD_CONFIG_READERS with the "
        "name of the loader that reads it via a direct path."
    )


def test_exempted_config_files_name_their_loader() -> None:
    """An exemption without a named loader is an unreviewed hole."""
    for name, reason in _NON_LOAD_CONFIG_READERS.items():
        assert (_CONFIG_DIR / name).exists(), (
            f"{name} is exempted from the reference check but no longer exists; drop the entry"
        )
        assert len(reason) > 20, f"{name} exemption has no substantive reason: {reason!r}"
        assert ".py" in reason or "::" in reason, (
            f"{name} exemption does not name a loader: {reason!r}"
        )


def test_the_deleted_file_stays_deleted() -> None:
    """`country_survival_rules.yml` was dead and its header was false; do not resurrect it."""
    assert not (_CONFIG_DIR / "country_survival_rules.yml").exists(), (
        "config/country_survival_rules.yml is back. It was deleted because nothing loaded it "
        "and its header wrongly claimed survival_mode.py did. If it is genuinely needed, wire "
        "it up in survival_mode.py AND remove the claim from this test."
    )


def test_rescued_thresholds_survive_in_the_live_file() -> None:
    """The four thresholds that existed ONLY in the dead file must still exist somewhere.

    This is the guard against the inverse mistake: deleting a dead file without checking
    whether it held values the live config lacked. `proxy_triggers` and `extreme_policy_rate`
    were the ones at risk.
    """
    import yaml

    live = yaml.safe_load(
        (_CONFIG_DIR / "country_protection_rules.yml").read_text(encoding="utf-8")
    )
    secondary = live.get("country_survival_secondary") or {}
    assert secondary, "country_survival_secondary is missing from country_protection_rules.yml"

    expected = {
        "extreme_policy_rate": 15.0,
        "inflation_crisis": 15.0,
        "reserves_depleted": 3.0,
        "current_account_crisis": -8.0,
    }
    for name, threshold in expected.items():
        assert name in secondary, f"{name} was lost when the dead file was deleted"
        assert float(secondary[name]["threshold"]) == pytest.approx(threshold), (
            f"{name} threshold changed from {threshold} to {secondary[name]['threshold']}"
        )


def test_rescued_triggers_declare_their_operators() -> None:
    """A threshold without its comparison operator is not a rule.

    The dead file carried `operator` and `variable` alongside each threshold; dropping them in
    the move would have preserved the number and lost the meaning.
    """
    import yaml

    live = yaml.safe_load(
        (_CONFIG_DIR / "country_protection_rules.yml").read_text(encoding="utf-8")
    )
    for name, spec in (live.get("country_survival_secondary") or {}).items():
        assert "variable" in spec, f"{name} has no variable"
        assert spec.get("operator") in (">", "<", ">=", "<=", "delta_gt"), (
            f"{name} has an unrecognised operator: {spec.get('operator')!r}"
        )
        assert "threshold" in spec, f"{name} has no threshold"
        assert spec.get("required") is False, (
            f"{name} should be required:false -- a missing input must not fire the trigger"
        )


def test_known_dead_files_record_a_reason() -> None:
    """An entry in `_KNOWN_DEAD` must explain why it was not simply deleted."""
    for name, reason in _KNOWN_DEAD.items():
        assert (_CONFIG_DIR / name).exists(), (
            f"{name} is recorded as known-dead but no longer exists; drop the entry"
        )
        assert len(reason) > 40, f"{name} known-dead entry has no substantive reason"
        assert "NOT deleted" in reason or "not deleted" in reason, (
            f"{name} does not say why deletion was deferred"
        )
