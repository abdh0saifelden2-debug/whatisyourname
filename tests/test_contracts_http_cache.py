"""R251: eighteenth contract -- `http_utils._read_cache` / `_cache_key`, the freshness rule.

Two rules that a cache silently breaks:

1. **`_cache_key` is deterministic and order-independent.** "Deterministic hash for a
   request (URL + sorted params)" -- so two dicts with the same items must hash the same
   whatever their insertion order, and `None` params must equal `{}`. A key that varied
   by insertion order would miss the cache every time the caller built the dict
   differently, and the miss is silent: the request just goes out again.
2. **`_read_cache` honours the TTL and never raises.** "Return cached response if it
   exists and is fresh, else None" -- a stale entry is `None` (so the caller refetches),
   a corrupt file is `None` (not an exception into the request path), and a missing
   file is `None`.

The discriminating case is the TTL boundary: a body that ignored `ttl_hours` would pass
"returns the cached value" and would serve stale data forever.
"""

from __future__ import annotations

import json
import os
import time

from operator1.contracts import Contract, ContractViolation, checked
from operator1.http_utils import _cache_key, _cache_path, _read_cache

_TTL = 24.0


def _write(cache_dir, key: str, payload, age_hours: float = 0.0):
    """Write a cache file and backdate its mtime by *age_hours*."""
    path = _cache_path(str(cache_dir), key)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    if age_hours:
        old = time.time() - age_hours * 3600
        os.utime(path, (old, old))
    return path


def _ensures_cache_key(args, _kwargs, result) -> bool:
    """A deterministic hex digest, independent of dict insertion order."""
    url = args[0]
    params = args[1] if len(args) > 1 else None
    if not isinstance(result, str) or len(result) != 64:
        return False
    if result != result.lower() or not all(c in "0123456789abcdef" for c in result):
        return False
    # Determinism: the same inputs must give the same key, and a re-ordered dict must too.
    if params:
        reversed_params = dict(reversed(list(params.items())))
        if _cache_key(url, reversed_params) != result:
            return False
    # `None` params must equal `{}` (both mean "no parameters").
    return not (params is None and _cache_key(url, {}) != result)


CACHE_KEY_CONTRACT = Contract(
    name="_cache_key",
    requires=None,
    ensures=_ensures_cache_key,
    cases=(
        ("https://a.com/d", {"a": 1, "b": 2}),
        ("https://a.com/d", {"b": 2, "a": 1}),
        ("https://a.com/d", {}),
        ("https://a.com/d", None),
        ("https://a.com/d?x=1", {"a": 1}),
    ),
)


def test_the_cache_key_contract_holds():
    assert CACHE_KEY_CONTRACT.check(_cache_key) == len(CACHE_KEY_CONTRACT.cases)


def test_the_key_is_independent_of_insertion_order():
    """A key that varied by dict order would silently miss every time."""
    a = _cache_key("https://a.com/d", {"a": 1, "b": 2})
    b = _cache_key("https://a.com/d", {"b": 2, "a": 1})
    assert a == b
    assert len(a) == 64 and a == a.lower()


def test_none_params_and_empty_params_are_the_same_request():
    assert _cache_key("https://a.com/d", None) == _cache_key("https://a.com/d", {})


def test_different_params_give_different_keys():
    assert _cache_key("https://a.com/d", {"a": 1}) != _cache_key("https://a.com/d", {"a": 2})
    assert _cache_key("https://a.com/1", None) != _cache_key("https://a.com/2", None)


def test_a_fresh_entry_is_returned(tmp_path):
    key = _cache_key("https://a.com/d", {"a": 1})
    _write(tmp_path, key, {"v": 42}, age_hours=0.0)
    assert _read_cache(str(tmp_path), key, _TTL) == {"v": 42}


def test_a_stale_entry_is_not_returned(tmp_path):
    """The discriminating half: ignoring the TTL would serve stale data forever."""
    key = _cache_key("https://a.com/d", {"a": 1})
    _write(tmp_path, key, {"v": 42}, age_hours=_TTL + 1)
    assert _read_cache(str(tmp_path), key, _TTL) is None


def test_the_ttl_boundary_is_at_ttl_hours(tmp_path):
    key = _cache_key("https://a.com/d", {"a": 1})
    _write(tmp_path, key, {"v": 1}, age_hours=_TTL - 1)
    assert _read_cache(str(tmp_path), key, _TTL) == {"v": 1}
    _write(tmp_path, key, {"v": 2}, age_hours=_TTL + 0.5)
    assert _read_cache(str(tmp_path), key, _TTL) is None


def test_a_missing_file_is_none_not_an_error(tmp_path):
    assert _read_cache(str(tmp_path), "no-such-key", _TTL) is None


def test_a_corrupt_file_is_none_not_an_error(tmp_path):
    """A corrupt cache must not raise into the request path."""
    key = _cache_key("https://a.com/d", {"a": 1})
    path = _cache_path(str(tmp_path), key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    assert _read_cache(str(tmp_path), key, _TTL) is None


def test_the_contract_refuses_two_broken_bodies():
    def key_ignores_sorting(url, params):
        """Insertion order leaks into the key: a cache that never hits."""
        raw = url + json.dumps(params or {})
        import hashlib

        return hashlib.sha256(raw.encode()).hexdigest()

    def read_ignores_ttl(cache_dir, key, _ttl_hours):
        """Serves a stale entry: the freshness rule is gone."""
        path = _cache_path(cache_dir, key)
        if not path.exists():
            return None
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    for broken, contract in (
        (key_ignores_sorting, CACHE_KEY_CONTRACT),
        (read_ignores_ttl, None),
    ):
        if contract is None:
            # No Contract for _read_cache (its cases need real files); falsify directly.
            import tempfile

            with tempfile.TemporaryDirectory() as d:
                k = _cache_key("https://a.com/d", None)
                _write(d, k, {"stale": True}, age_hours=_TTL + 1)
                assert broken(d, k, _TTL) == {"stale": True}, "the broken body must serve stale"
                assert _read_cache(d, k, _TTL) is None, "the real body must refuse it"
            continue
        try:
            contract.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_cache_key, CACHE_KEY_CONTRACT)
    assert len(wrapped("https://a.com/d", {"a": 1})) == 64
    assert getattr(wrapped, "__wrapped__", None) is _cache_key
