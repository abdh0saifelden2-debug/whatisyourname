"""Load YAML configuration files from the config/ directory."""

from __future__ import annotations

import contextlib
import logging
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

_cache: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Strict YAML loading
# ---------------------------------------------------------------------------


class DuplicateKeyError(ValueError):
    """Raised when a config file declares the same mapping key twice."""


class _UniqueKeyLoader(yaml.SafeLoader):
    """``SafeLoader`` that refuses duplicate mapping keys.

    ``yaml.safe_load`` keeps the *last* occurrence of a duplicated key and
    silently discards the earlier one. In a config file that means a whole block
    becomes dead settings with no symptom at all -- the value is simply absent.

    This is not hypothetical here: three duplicated top-level blocks in
    ``config/scoring_weights.yml`` left **18 config keys** silently dead until a
    duplicate-key check was added to that one loader. The check existed only
    there, so the other 14 config files had no protection. Moving it here covers
    all of them.
    """


def _reject_duplicate_keys(loader: yaml.Loader, node: yaml.Node, deep: bool = False) -> Any:
    seen: set[Any] = set()
    for key_node, _value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        # An unhashable key would already be invalid YAML for our purposes.
        try:
            duplicate = key in seen
        except TypeError:
            duplicate = False
        if duplicate:
            raise DuplicateKeyError(
                f"Duplicate YAML key {key!r} at line {key_node.start_mark.line + 1}. "
                "Merge the duplicate blocks: the last occurrence silently overrides "
                "the earlier ones, which makes their settings dead config."
            )
        # An unhashable key cannot be compared for duplication; skip it rather
        # than fail the whole config load.
        with contextlib.suppress(TypeError):
            seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep=deep)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _reject_duplicate_keys,
)


def load_yaml_strict(path: Path | str) -> dict[str, Any]:
    """Parse a YAML file, refusing duplicate mapping keys.

    Returns an empty dict for an empty file, matching ``yaml.safe_load``.
    """
    with open(path, encoding="utf-8") as fh:
        return yaml.load(fh, Loader=_UniqueKeyLoader) or {}


def load_config(name: str, *, reload: bool = False) -> dict[str, Any]:
    """Load a YAML config by name (without extension).

    Parameters
    ----------
    name:
        Config filename stem, e.g. ``"global_config"`` loads
        ``config/global_config.yml``.
    reload:
        If *True*, bypass the in-memory cache and re-read from disk.

    Returns
    -------
    dict
        Parsed YAML as a Python dict.

    Raises
    ------
    FileNotFoundError
        If the config file does not exist.
    """
    if not reload and name in _cache:
        return _cache[name]

    path = _CONFIG_DIR / f"{name}.yml"
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    # Strict: a duplicated key would otherwise vanish without a trace.
    data = load_yaml_strict(path)

    logger.debug("Loaded config %s from %s", name, path)
    _cache[name] = data
    return data


def get_global_config() -> dict[str, Any]:
    """Convenience accessor for ``config/global_config.yml``."""
    return load_config("global_config")
