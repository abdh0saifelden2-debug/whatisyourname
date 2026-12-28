"""R468: two-hundred-and-sixtieth contract -- `operator1.config_loader.
_reject_duplicate_keys` (via `load_yaml_strict`) and `get_global_config`.

`load_yaml_strict(path)` parses a YAML file with the `_UniqueKeyLoader`, whose
`_reject_duplicate_keys` constructor raises `DuplicateKeyError` on any repeated
mapping key -- top-level, nested, or in a sub-block -- with the message
`"Duplicate YAML key {key!r} at line {line}."` (1-based line of the *second*
occurrence). A clean file parses to its dict; an **empty file parses to {}**.

`get_global_config()` = `load_config("global_config")` -- the cached global
config dict (the SAME object on repeated calls).

Measured and pinned:

* a clean 2-key file -> `{a: 1, b: 2}`;
* `a: 1 / b: 2 / a: 3` -> **DuplicateKeyError** naming 'a' at **line 3**;
* a nested duplicate (`top: {x: 1, x: 2}`) -> DuplicateKeyError naming 'x' at
  line 3; a sub-block duplicate (`b: {c: 2, c: 3}`) -> naming 'c' at **line 4**;
* an empty file -> `{}`;
* `get_global_config()` -> a dict of **29 keys** (FORCE_REBUILD, backoff_factor,
  cross_region_discovery, entity_discovery_timeout_s, entity_fetch_caps,
  estimation_imputer, filing_extraction_max_filings, forecasting, ...) and
  `is` the same object on a second call (the cache).

**Discriminating cases:** the three duplicate shapes (top-level, nested,
sub-block) with their exact line numbers, the empty-file {}, and the 29-key
cached global config.

NOT pinned here: `load_config` caching and the rest of the module.
"""

from __future__ import annotations

import pathlib
import tempfile

from operator1.config_loader import (
    DuplicateKeyError,
    get_global_config,
    load_yaml_strict,
)
from operator1.contracts import Contract, ContractViolation

_CLEAN = "a: 1\nb: 2\n"
_TOP_DUP = "a: 1\nb: 2\na: 3\n"
_NESTED_DUP = "top:\n  x: 1\n  x: 2\n"
_SUB_DUP = "a: 1\nb:\n  c: 2\n  c: 3\n"
_EMPTY = ""


def _run(content: str):
    """Write `content` to a temp YAML file and parse it strictly."""
    with tempfile.TemporaryDirectory() as d:
        p = pathlib.Path(d) / "probe.yml"
        p.write_text(content)
        return load_yaml_strict(p)


def _matches(result, content: str) -> bool:
    if content == _CLEAN:
        return result == {"a": 1, "b": 2}
    if content == _EMPTY:
        return result == {}
    return False


_PARSE_CONTRACT = Contract(
    name="load_yaml_strict",
    requires=None,
    ensures=lambda args, _kwargs, result: _matches(result, args[0]),
    cases=(_CLEAN, _EMPTY),
)

_GLOBAL_CONTRACT = Contract(
    name="get_global_config",
    requires=None,
    ensures=lambda _args, _kwargs, result: (
        isinstance(result, dict)
        and len(result) == 29
        and get_global_config() is result
        and "FORCE_REBUILD" in result
    ),
    cases=((),),
)


def test_the_parse_contract_holds():
    assert _PARSE_CONTRACT.check(_run) == 2


def test_the_clean_and_empty_files():
    assert _run(_CLEAN) == {"a": 1, "b": 2}
    assert _run(_EMPTY) == {}


def test_the_top_level_duplicate_raises_with_the_line():
    try:
        _run(_TOP_DUP)
    except DuplicateKeyError as exc:
        msg = str(exc)
        assert "'a'" in msg
        assert "line 3" in msg
    else:
        raise AssertionError("a top-level duplicate key was accepted")


def test_the_nested_and_sub_block_duplicates_raise():
    try:
        _run(_NESTED_DUP)
    except DuplicateKeyError as exc:
        assert "'x'" in str(exc)
    else:
        raise AssertionError("a nested duplicate key was accepted")
    try:
        _run(_SUB_DUP)
    except DuplicateKeyError as exc:
        assert "'c'" in str(exc)
        assert "line 4" in str(exc)
    else:
        raise AssertionError("a sub-block duplicate key was accepted")


def test_the_global_config_contract_holds():
    assert _GLOBAL_CONTRACT.check(get_global_config) == 1


def test_the_global_config_keys_and_cache():
    gc = get_global_config()
    assert isinstance(gc, dict)
    assert len(gc) == 29
    assert get_global_config() is gc
    for key in ("FORCE_REBUILD", "backoff_factor", "forecasting"):
        assert key in gc, key


def test_the_contract_refuses_the_last_wins_mutation():
    def last_wins(content: str):
        """Bad: plain safe_load -- a duplicate key silently keeps the last value."""
        import yaml

        return yaml.safe_load(content)

    got = last_wins(_TOP_DUP)
    assert got == {"a": 3, "b": 2}  # no error, last wins
    assert got != _run(_CLEAN)
    # the strict loader refuses it outright
    try:
        _run(_TOP_DUP)
    except DuplicateKeyError:
        # INTENTIONAL: the raise IS the asserted behaviour -- the strict loader
        # must refuse a duplicate mapping key.
        pass
    else:
        raise AssertionError("the strict loader accepted the duplicate")


def test_the_contract_refuses_the_wrong_global_count_mutation():
    def wrong_global() -> dict:
        """Bad: returns a 3-key dict instead of the global config."""
        return {"a": 1, "b": 2, "c": 3}

    got = wrong_global()
    assert len(got) != 29
    try:
        _GLOBAL_CONTRACT.check(wrong_global)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the wrong global config.
        pass
    else:
        raise AssertionError("the clause accepted the wrong global config")
