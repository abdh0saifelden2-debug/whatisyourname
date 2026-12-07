"""Regressions for behaviour recovered from the archived Kaggle bundle.

Both modules were found by diffing the local tree against the copy shipped to
Kaggle. The shipped copies were at a later revision and contained work that had
never been committed, so it was lost when the local tree diverged. Neither
behaviour had any test, which is why it could vanish without anything failing.
"""

from __future__ import annotations

import textwrap

import pytest

from operator1 import scoring_weights as sw
from operator1 import secrets_loader as sl

# ---------------------------------------------------------------------------
# secrets_loader: keys must be found wherever the dashboard shipped them
# ---------------------------------------------------------------------------


def test_kaggle_env_files_empty_off_kaggle():
    """On a laptop /kaggle/input does not exist, so this is an empty list."""
    assert sl._kaggle_env_files() == []


def test_kaggle_env_files_finds_mounts(monkeypatch, tmp_path):
    """Every kaggle.env under the input root is found, sorted for stability."""
    (tmp_path / "dataset-a").mkdir()
    (tmp_path / "dataset-b").mkdir()
    a = tmp_path / "dataset-a" / "kaggle.env"
    b = tmp_path / "dataset-b" / "kaggle.env"
    a.write_text("A=1\n", encoding="utf-8")
    b.write_text("B=2\n", encoding="utf-8")

    real_path = sl.Path

    # Redirect the /kaggle/input lookup to the temp tree.
    def fake_path(arg):
        if arg == "/kaggle/input":
            return tmp_path
        return real_path(arg)

    monkeypatch.setattr(sl, "Path", fake_path)
    found = sl._kaggle_env_files()
    assert found == sorted([a, b])


def test_merge_env_file_sets_variables(monkeypatch, tmp_path):
    """Keys are populated from the file."""
    env = tmp_path / "kaggle.env"
    env.write_text("MERGE_TEST_ALPHA=one\nMERGE_TEST_BETA=two\n", encoding="utf-8")
    monkeypatch.delenv("MERGE_TEST_ALPHA", raising=False)
    monkeypatch.delenv("MERGE_TEST_BETA", raising=False)
    sl._merge_env_file(env)
    import os

    assert os.environ["MERGE_TEST_ALPHA"] == "one"
    assert os.environ["MERGE_TEST_BETA"] == "two"


def test_manual_fallback_is_reached_when_dotenv_is_absent(monkeypatch, tmp_path):
    """With python-dotenv unavailable, the manual parser must still load keys.

    This is the path the recovered indentation fix protects: previously the
    manual branch lived inside the ImportError handler with an extra nesting
    level, so it was easy to read as unreachable.
    """
    import builtins
    import os

    env = tmp_path / "kaggle.env"
    env.write_text(
        textwrap.dedent(
            """
            # comment line
            MERGE_MANUAL_ALPHA=one
            MERGE_MANUAL_BETA=two

            MERGE_MANUAL_EMPTY=
            """
        ).lstrip()
        + "\n",
        encoding="utf-8",
    )
    for k in ("MERGE_MANUAL_ALPHA", "MERGE_MANUAL_BETA", "MERGE_MANUAL_EMPTY"):
        monkeypatch.delenv(k, raising=False)

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "dotenv":
            raise ImportError("simulated: python-dotenv not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    sl._merge_env_file(env)

    assert os.environ["MERGE_MANUAL_ALPHA"] == "one"
    assert os.environ["MERGE_MANUAL_BETA"] == "two"
    # The manual parser deliberately skips empties (unlike the dotenv path).
    assert "MERGE_MANUAL_EMPTY" not in os.environ


def test_merge_env_file_does_not_override_existing(monkeypatch, tmp_path):
    """setdefault semantics: an already-set variable wins."""
    import os

    env = tmp_path / "kaggle.env"
    env.write_text("MERGE_TEST_KEEP=from_file\n", encoding="utf-8")
    monkeypatch.setenv("MERGE_TEST_KEEP", "from_env")
    sl._merge_env_file(env)
    assert os.environ["MERGE_TEST_KEEP"] == "from_env"


def test_load_dotenv_is_callable_off_kaggle():
    """No Kaggle mount and no .env must be a no-op, not an error."""
    sl._load_dotenv()


# ---------------------------------------------------------------------------
# scoring_weights: duplicate keys are a silent-config bug, so reject them
# ---------------------------------------------------------------------------


def test_duplicate_yaml_keys_are_rejected(tmp_path, monkeypatch):
    """yaml.safe_load keeps the last duplicate, making earlier keys dead config."""
    cfg = tmp_path / "scoring_weights.yml"
    cfg.write_text(
        textwrap.dedent(
            """
            alpha:
              x: 1
            beta:
              y: 2
            alpha:
              z: 3
            """
        ).lstrip(),
        encoding="utf-8",
    )
    monkeypatch.setattr(sw, "_CONFIG_PATH", cfg)
    with pytest.raises(ValueError, match="Duplicate YAML key 'alpha'"):
        sw._load()


def test_real_scoring_weights_load_without_duplicates():
    """The shipped config must be free of duplicate top-level keys."""
    data = sw._load()
    assert data, "scoring weights failed to load"
    # The three keys that were duplicated before the merge must all be present
    # with BOTH of their former key sets merged into one block.
    assert "put_call_ratio_weight" in data["options_signals"]
    assert "delta_threshold" in data["options_signals"]
    assert "sector_rs_weight" in data["cross_asset_signals"]
    assert "momentum_window" in data["cross_asset_signals"]
    assert "fomc_proximity_days" in data["event_calendar"]
    assert "uncertainty_decay_rate" in data["event_calendar"]


def test_missing_config_returns_empty_without_raising(tmp_path, monkeypatch):
    monkeypatch.setattr(sw, "_CONFIG_PATH", tmp_path / "nope.yml")
    assert sw._load() == {}
