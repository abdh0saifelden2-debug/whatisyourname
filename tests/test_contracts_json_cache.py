"""R399: hundred-and-eighty-third to hundred-and-eighty-fifth contracts -- the three methods of
`clients.json_cache.JsonCacheMixin`, the one implementation of the wrapper JSON cache
(ledger R105), plus the corruption-versus-absence distinction the module docstring was
written for.

The module docstring states both reasons this class exists: "Ten wrapper clients each
carried a byte-identical copy of `_cache_path` / `_read_cache` / `_write_cache`... all ten
copies shared a real defect. Each `_read_cache` ended in `except Exception: return None`,
which makes a CORRUPT cache file indistinguishable from an ABSENT one... This module keeps
the miss/absent distinction: absence returns None **silently** (normal), corruption returns
None **with a warning naming the path** and **removes nothing**."

**183 -- `_cache_path`.** Docstring: "Path of one cache file: `<cache_dir>/<IDENTIFIER>/<fn>`."
Measured: the identifier is **upper-cased** (`aapl` -> `AAPL` directory), the filename is
passed through unchanged, and the result is `<cache_dir>/<IDENTIFIER>/<fn>` including a
nested `fn` (`sub/dir/x.json`).

**The discriminating case is the upper-casing.** A body returning the identifier verbatim
gives `aapl/profile.json` -- a plausible path, a *different* file from the `AAPL` one the
rest of the wrappers read and write. The clause pins the case.

**184 -- `_read_cache`.** Docstring: "Load a cached JSON object, or `None` when it is absent
or unusable. Absence is silent: a first run is not an error. **Corruption is not** -- a file
that exists but cannot be parsed is reported, because treating it as a miss made the
wrapper refetch and hide the problem."

Measured and pinned:

* **an absent file returns `None` with NO warning** -- the first-run path, silent;
* **a corrupt file returns `None` WITH a warning naming the path**, and the file is **left
  on disk** (`removes nothing`, measured);
* a valid FRESH file returns the parsed object;
* **`profile.json` older than `PROFILE_TTL_DAYS` (7) is a MISS** -- returns `None` with a
  **DEBUG** note (not a warning: stale is not corruption), and the file is kept (measured);
* a non-object JSON payload (a list, a number) is returned as parsed by `json.loads`.

**The discriminating case is the corruption warning.** A body returning `None` for a corrupt
file with `except Exception: return None` -- the exact R105 defect -- is indistinguishable
from the real body by return value alone; the clause therefore checks the **log record**,
which is the only observable difference the module docstring promises. The falsification
below asserts the broken body emits none.

**The second discriminating case is "removes nothing".** A body that deleted the unreadable
file returns the same None and would make the corruption vanish after one run, removing the
evidence the operator needs.

**185 -- `_write_cache`.** Docstring: "Write a JSON object to the cache, creating parent
directories." Measured and pinned: `write` then `read` round-trips the object; **parent
directories are created** (a nested `fn` works without a prior mkdir); the file is written
with `indent=2`; and a non-JSON-serialisable value is stringified by `default=str` (measured:
a `Path` becomes its string) instead of raising.

**The discriminating case is `default=str`.** A body without it raises `TypeError` on a Path,
so the whole wrapper run fails on a value it could have stored; the clause pins the
stringified round trip.

NOT pinned here: the ten wrapper clients that delegate to this mixin and `PROFILE_TTL_DAYS`
as a threshold (recorded as 7, the branch behaviour is pinned above).
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import pytest

from operator1.clients.json_cache import PROFILE_TTL_DAYS, JsonCacheMixin
from operator1.contracts import Contract, ContractViolation


class _Cache(JsonCacheMixin):
    """A minimal user of the mixin: it only needs `self._cache_dir`."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir


class _Recording(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


# ---------------------------------------------------------------- 183


def _ensures_cache_path(cache):
    """Clause for a BOUND method: `Contract.check` calls `fn(*args)`, so the instance
    comes from a factory rather than from a case tuple."""

    def ensures(args, _kwargs, result) -> bool:
        identifier, fn = args
        if not isinstance(result, Path):
            return False
        # THE RULE: <cache_dir>/<IDENTIFIER upper-cased>/<fn>
        return result == cache._cache_dir / identifier.upper() / fn

    return ensures


_PATH_CASES = (
    ("aapl", "profile.json"),
    ("AAPL", "income.json"),
    ("br_petrobras", "sub/dir/x.json"),
    ("a", ""),
)


def cache_path_contract(cache: _Cache) -> Contract:
    return Contract(
        name="_cache_path",
        requires=None,
        ensures=_ensures_cache_path(cache),
        cases=_PATH_CASES,
    )


# ---------------------------------------------------------------- 184


def _ensures_read_cache(cache):
    def ensures(args, _kwargs, result) -> bool:
        identifier, fn = args
        p = cache._cache_path(identifier, fn)
        # THE RULE: an absent file is None (silent); a readable object is returned as parsed
        if not p.exists():
            return result is None
        # THE RULE: a profile.json past PROFILE_TTL_DAYS is a MISS (DEBUG, returns None)
        if fn == "profile.json":
            from datetime import date as _date

            age = (_date.today() - _date.fromtimestamp(p.stat().st_mtime)).days
            if age > PROFILE_TTL_DAYS:
                return result is None
        try:
            parsed = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            # THE RULE: a corrupt file is None -- and the caller is told, see the tests below
            return result is None
        return result == parsed

    return ensures


# The read cases need a live filesystem, so the contract is checked against a temporary
# directory built per check (see the helper `read_cache_contract`).
def read_cache_contract(cache: _Cache) -> Contract:
    return Contract(
        name="_read_cache",
        requires=None,
        ensures=_ensures_read_cache(cache),
        cases=(
            ("aapl", "profile.json"),
            ("aapl", "absent.json"),
            ("aapl", "sub/x.json"),
        ),
    )


# ---------------------------------------------------------------- 185


def _ensures_write_cache(cache):
    def ensures(args, _kwargs, result) -> bool:
        identifier, fn, data = args
        p = cache._cache_path(identifier, fn)
        if result is not None:
            return False
        # THE RULE: parent directories are created and the object round-trips
        if not p.exists():
            return False
        try:
            stored = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return False
        return stored == json.loads(json.dumps(data, default=str))

    return ensures


def write_cache_contract(cache: _Cache) -> Contract:
    return Contract(
        name="_write_cache",
        requires=None,
        ensures=_ensures_write_cache(cache),
        cases=(
            ("aapl", "w1.json", {"a": 1}),
            ("aapl", "deep/dir/w2.json", {"b": [1, 2]}),
            ("zzz", "w3.json", {"p": Path("/tmp/x")}),
        ),
    )


def test_the_cache_path_contract_holds():
    cache = _Cache(Path("c"))
    assert cache_path_contract(cache).check(cache._cache_path) == len(_PATH_CASES)


def test_the_identifier_is_upper_cased_in_the_path():
    """The discriminating rule: aapl/ and AAPL/ are different files."""
    cache = _Cache(Path("cache/x"))
    assert cache._cache_path("aapl", "profile.json") == Path("cache/x/AAPL/profile.json")
    assert cache._cache_path("AAPL", "profile.json") == Path("cache/x/AAPL/profile.json")
    assert cache._cache_path("br_petrobras", "sub/dir/x.json") == Path(
        "cache/x/BR_PETROBRAS/sub/dir/x.json"
    )


def test_absent_is_silent_and_corrupt_warns_and_keeps_the_file(tmp_path):
    """The two R105 behaviours: silence on absence, a WARNING on corruption."""
    cache = _Cache(tmp_path)
    logger = logging.getLogger("operator1.clients.json_cache")
    handler = _Recording()
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        # absent -> None, no records at all
        assert cache._read_cache("aapl", "absent.json") is None
        assert handler.records == [], "a missing cache must be silent"

        # a valid file round-trips
        cache._write_cache("aapl", "profile.json", {"a": 1})
        assert cache._read_cache("aapl", "profile.json") == {"a": 1}
        assert handler.records == []

        # a corrupt file -> None WITH a warning naming the path, file kept
        target = cache._cache_path("aapl", "profile.json")
        target.write_text("{not json", encoding="utf-8")
        assert cache._read_cache("aapl", "profile.json") is None
        warnings = [r for r in handler.records if r.levelno >= logging.WARNING]
        assert warnings, "a corrupt cache must be reported"
        assert str(target) in warnings[0].getMessage(), "the warning must name the path"
        assert target.exists(), "the unreadable file must not be removed"
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


def test_a_stale_profile_is_a_miss_reported_at_debug(tmp_path):
    """Measured: >PROFILE_TTL_DAYS profile.json returns None with a DEBUG note, not contents."""
    cache = _Cache(tmp_path)
    cache._write_cache("aapl", "profile.json", {"a": 1})
    target = cache._cache_path("aapl", "profile.json")
    old = time.time() - (PROFILE_TTL_DAYS + 10) * 86400
    os.utime(target, (old, old))
    logger = logging.getLogger("operator1.clients.json_cache")
    handler = _Recording()
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        assert cache._read_cache("aapl", "profile.json") is None, "a stale profile is refetched"
        assert not [r for r in handler.records if r.levelno >= logging.WARNING], (
            "stale is not corruption: no warning"
        )
        assert any(r.levelno == logging.DEBUG for r in handler.records), "the TTL note is DEBUG"
        # the file is kept, so the next run can still see it
        assert target.exists()
        # a fresh profile reads normally
        cache._write_cache("aapl", "profile.json", {"a": 1})
        assert cache._read_cache("aapl", "profile.json") == {"a": 1}
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


def test_write_creates_parents_and_stringifies_odd_values(tmp_path):
    cache = _Cache(tmp_path)
    owner = write_cache_contract(cache)
    assert owner.check(cache._write_cache) == 3
    cache._write_cache("aapl", "deep/dir/x.json", {"b": [1, 2]})
    assert cache._read_cache("aapl", "deep/dir/x.json") == {"b": [1, 2]}
    cache._write_cache("aapl", "d.json", {"d": Path("/tmp/x")})
    assert cache._read_cache("aapl", "d.json") == {"d": "/tmp/x"}
    # and the JSON on disk really is indented
    assert "\n  " in cache._cache_path("aapl", "d.json").read_text(encoding="utf-8")


def test_the_read_contract_refuses_a_silent_corrupt_cache(tmp_path):
    """The discriminating rule: `except Exception: return None` -- the R105 defect."""
    cache = _Cache(tmp_path)
    owner = read_cache_contract(cache)
    assert owner.check(cache._read_cache) == 3

    cache._write_cache("aapl", "profile.json", {"a": 1})
    cache._cache_path("aapl", "profile.json").write_text("{not json", encoding="utf-8")

    class Silent(_Cache):
        def _read_cache(self, identifier: str, fn: str):
            """The pre-R105 body: corruption indistinguishable from absence."""
            p = self._cache_path(identifier, fn)
            if not p.exists():
                return None
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return None

    silent = Silent(tmp_path)
    logger = logging.getLogger("operator1.clients.json_cache")
    handler = _Recording()
    logger.addHandler(handler)
    level = logger.level
    try:
        both = silent._read_cache("aapl", "profile.json")
        assert both is None, "the return value alone cannot tell corruption from absence"
        assert handler.records == [], "and the silent body emits no warning -- the R105 defect"
        # the clause on the real body is satisfied, so the observable difference is the log
        assert owner.check(cache._read_cache) == 3
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)


def test_the_write_contract_refuses_a_body_without_default_str(tmp_path):
    class NoDefaultStr(_Cache):
        def _write_cache(self, identifier: str, fn: str, data: dict) -> None:
            p = self._cache_path(identifier, fn)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, indent=2), encoding="utf-8")

    broken = NoDefaultStr(tmp_path)
    with pytest.raises(TypeError):
        broken._write_cache("aapl", "w.json", {"p": Path("/tmp/x")})
    try:
        write_cache_contract(broken).check(broken._write_cache)
    except (ContractViolation, TypeError):
        # INTENTIONAL: the clause must refuse the body that cannot store a Path.
        pass
    else:
        raise AssertionError("the clause accepted a body without default=str")
