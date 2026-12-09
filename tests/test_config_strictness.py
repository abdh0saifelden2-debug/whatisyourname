"""Tests for strict YAML config loading.

## Why this exists

`yaml.safe_load` keeps the **last** occurrence of a duplicated mapping key and
silently drops the earlier one. In a config file that means a whole block becomes
dead settings with no error, no warning, and no symptom other than a value being
absent.

This is not hypothetical: three duplicated top-level blocks in
`config/scoring_weights.yml` left **18 config keys** silently dead. A duplicate
check was added to that one loader -- but the other 14 config files had no
protection, which is what these tests pin down.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from operator1.config_loader import (
    DuplicateKeyError,
    load_config,
    load_yaml_strict,
)


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "cfg.yml"
    path.write_text(body, encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# The bug being prevented
# --------------------------------------------------------------------------


def test_plain_yaml_silently_drops_the_duplicate(tmp_path):
    """Document the behaviour we are guarding against.

    If this ever stops being true, the strict loader is unnecessary -- so the
    test records the premise rather than assuming it.
    """
    path = _write(tmp_path, "section:\n  a: 1\nsection:\n  b: 2\n")

    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh)

    assert data == {"section": {"b": 2}}, "safe_load no longer collapses duplicates"
    assert "a" not in data["section"], "the dropped key must actually be absent"


def test_strict_loader_rejects_top_level_duplicate(tmp_path):
    path = _write(tmp_path, "section:\n  a: 1\nsection:\n  b: 2\n")

    with pytest.raises(DuplicateKeyError) as excinfo:
        load_yaml_strict(path)

    message = str(excinfo.value)
    assert "section" in message
    assert "line 3" in message, "the error should point at the second occurrence"
    assert "dead config" in message, "the error should say why it matters"


def test_strict_loader_rejects_nested_duplicate(tmp_path):
    """Duplication inside a nested mapping must be caught too."""
    path = _write(
        tmp_path,
        "outer:\n  inner:\n    a: 1\n    a: 2\n",
    )

    with pytest.raises(DuplicateKeyError) as excinfo:
        load_yaml_strict(path)

    assert "inner" not in str(excinfo.value)
    assert "'a'" in str(excinfo.value)


def test_duplicate_key_error_is_a_value_error():
    """Callers catching ValueError keep working."""
    assert issubclass(DuplicateKeyError, ValueError)


# --------------------------------------------------------------------------
# It must not break valid configs
# --------------------------------------------------------------------------


def test_normal_config_loads(tmp_path):
    path = _write(tmp_path, "a: 1\nb:\n  c: 2\n  d: [1, 2, 3]\n")
    assert load_yaml_strict(path) == {"a": 1, "b": {"c": 2, "d": [1, 2, 3]}}


def test_empty_file_returns_empty_dict(tmp_path):
    """Matches ``yaml.safe_load`` behaviour: an empty file is not an error."""
    path = _write(tmp_path, "")
    assert load_yaml_strict(path) == {}


def test_comment_only_file_returns_empty_dict(tmp_path):
    path = _write(tmp_path, "# nothing but a comment\n")
    assert load_yaml_strict(path) == {}


def test_repeated_values_across_sections_are_fine(tmp_path):
    """Only a repeated *key in the same mapping* is a problem."""
    path = _write(tmp_path, "x:\n  value: 1\ny:\n  value: 2\n")
    assert load_yaml_strict(path) == {"x": {"value": 1}, "y": {"value": 2}}


def test_list_of_mappings_with_same_keys_is_fine(tmp_path):
    """A list of records legitimately repeats keys within each element."""
    path = _write(
        tmp_path,
        "rows:\n  - name: a\n    n: 1\n  - name: b\n    n: 2\n",
    )
    data = load_yaml_strict(path)
    assert [r["name"] for r in data["rows"]] == ["a", "b"]


# --------------------------------------------------------------------------
# The real configs must still load
# --------------------------------------------------------------------------


def test_every_shipped_config_loads():
    """All config/*.yml must parse under the strict loader.

    If a future edit introduces a duplicate key, this fails here rather than
    silently disabling settings at runtime.
    """
    config_dir = Path(__file__).resolve().parents[1] / "config"
    files = sorted(config_dir.glob("*.yml"))
    assert files, "no config files found -- wrong path?"

    for path in files:
        # Raises DuplicateKeyError on duplication; that is the point.
        data = load_yaml_strict(path)
        assert isinstance(data, dict), f"{path.name} did not parse to a dict"


def test_load_config_api_returns_dicts_for_all_names():
    """The public accessor must keep working for every config name."""
    config_dir = Path(__file__).resolve().parents[1] / "config"
    for path in sorted(config_dir.glob("*.yml")):
        assert isinstance(load_config(path.stem, reload=True), dict)
