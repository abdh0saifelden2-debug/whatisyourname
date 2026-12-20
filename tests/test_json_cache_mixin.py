"""R105: one wrapper cache implementation, and corruption must be visible.

Ten wrapper clients carried byte-identical copies of `_cache_path`/`_read_cache`/
`_write_cache`, and all ten ended in `except Exception: return None` -- so a CORRUPT
cache file was indistinguishable from an ABSENT one. A truncated JSON file therefore
read as a cache miss: the wrapper silently refetched, the run looked healthy, and the
bad file stayed on disk to repeat the behaviour next run.
"""

from __future__ import annotations

import pathlib

import pytest

from operator1.clients.json_cache import PROFILE_TTL_DAYS, JsonCacheMixin


class _Client(JsonCacheMixin):
    def __init__(self, cache_dir: pathlib.Path) -> None:
        self._cache_dir = cache_dir


def test_absent_cache_returns_none_silently(tmp_path: pathlib.Path) -> None:
    """A first run is not an error; absence must stay quiet."""
    assert _Client(tmp_path)._read_cache("AAPL", "x.json") is None


def test_roundtrip_preserves_the_object(tmp_path: pathlib.Path) -> None:
    c = _Client(tmp_path)
    c._write_cache("AAPL", "x.json", {"a": 1, "b": [2, 3]})
    assert c._read_cache("AAPL", "x.json") == {"a": 1, "b": [2, 3]}


def test_the_path_layout_is_upper_cased_identifier(tmp_path: pathlib.Path) -> None:
    """Callers rely on this layout; changing it would orphan every existing cache."""
    p = _Client(tmp_path)._cache_path("aapl", "x.json")
    assert p == tmp_path / "AAPL" / "x.json"


def test_corrupt_cache_is_reported_not_silently_treated_as_a_miss(
    tmp_path: pathlib.Path, caplog: pytest.LogCaptureFixture
) -> None:
    """THE R105 DEFECT: corruption used to look exactly like absence."""
    c = _Client(tmp_path)
    c._cache_path("AAPL", "x.json").parent.mkdir(parents=True)
    c._cache_path("AAPL", "x.json").write_text("{not json", encoding="utf-8")

    with caplog.at_level("WARNING"):
        assert c._read_cache("AAPL", "x.json") is None

    assert any("unreadable" in r.message for r in caplog.records), (
        "a corrupt cache file produced no warning; it is still indistinguishable from an "
        "absent one, which is the defect this module exists to fix"
    )
    # The bad file must NOT be deleted: the operator needs it to diagnose.
    assert c._cache_path("AAPL", "x.json").exists()


def test_a_stale_profile_cache_is_treated_as_absent(tmp_path: pathlib.Path) -> None:
    """The 7-day profile TTL is behaviour callers depend on; keep it."""
    c = _Client(tmp_path)
    c._write_cache("AAPL", "profile.json", {"name": "x"})
    p = c._cache_path("AAPL", "profile.json")
    import os
    import time

    old = time.time() - (PROFILE_TTL_DAYS + 2) * 86400
    os.utime(p, (old, old))
    assert c._read_cache("AAPL", "profile.json") is None


def test_every_wrapper_delegates_to_the_one_implementation() -> None:
    """Ten copies is what allowed a single defect to exist in ten places."""
    from operator1.clients.json_cache import JsonCacheMixin as M

    wrappers = [
        ("sg_sgx", "SGSgxClient"),
        ("ae_dfm", "AEDfmClient"),
        ("in_bse", "INBseClient"),
        ("cn_sse", "CNSseClient"),
        ("mx_bmv", "MXBmvClient"),
        ("za_jse", "ZAJseClient"),
        ("ch_six", "CHSixClient"),
        ("ca_sedar", "CASedarClient"),
        ("hk_hkex", "HKHkexClient"),
        ("au_asx", "AUAsxClient"),
    ]
    import importlib

    missing = []
    for mod_name, cls_name in wrappers:
        mod = importlib.import_module(f"operator1.clients.{mod_name}")
        cls = getattr(mod, cls_name)
        if not issubclass(cls, M):
            missing.append(cls_name)
    assert not missing, f"{missing} do not use the shared cache implementation"
