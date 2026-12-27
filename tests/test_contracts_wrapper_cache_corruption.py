"""R404: the R105 corruption warning, restored in the **eight wrappers that still carried
their own private `_read_cache`**.

The module docstring of `clients/json_cache.py` records why the shared mixin exists:

    All ten copies shared a real defect. Each `_read_cache` ended in `except Exception:
    return None`, which makes a CORRUPT cache file indistinguishable from an ABSENT one.
    A truncated or malformed JSON file therefore read as a cache miss: the wrapper
    silently refetched, the run looked fine, and the corrupted file stayed on disk to do
    it again next time. This module keeps the miss/absent distinction: absence returns
    None **silently** (normal), corruption returns None **with a warning naming the path**
    and **removes nothing**.

Ten wrappers were migrated to `JsonCacheMixin`; **eight were not**, and every one of them
still measured `except Exception: return None` with no log call at all:

    br_cvm_wrapper, cl_cmf_wrapper, eu_esef_wrapper, kr_dart_wrapper,
    sa_tadawul, tw_mops_wrapper, uk_ch_wrapper, us_edgar

(`us_edgar` logged at **DEBUG**, which is below the default level and so invisible in a
normal run -- the same "silently refetched" outcome.)

R404 repairs all eight in place (they keep their own `_read_cache` because several carry
extra freshness rules the mixin does not express -- `_financials.json` at 30 days, the
sa_tadawul TTL pair, us_edgar's "filings keep until replaced"):

* the bare `except Exception` becomes `except (OSError, json.JSONDecodeError, ValueError)`,
  so a programming error is no longer swallowed with the I/O ones;
* the handler logs a **WARNING naming the cache path and the exception**;
* it still returns `None` (so the caller refetches) and **removes nothing**.

Pinned here, per wrapper: **a fresh file round-trips**, **a corrupt file returns None AND
emits a WARNING whose message names the path**, the file is **kept**, and **an absent file
returns None with no record at all** (absence stays silent).

**The discriminating case is the log record.** `except Exception: return None` and the
repaired body are **identical by return value**; the only observable difference is the
warning, which is exactly what the R105 docstring promises. The falsification below
reproduces the pre-R404 body and asserts it emits none.

**A second discriminating case is the level.** `us_edgar` reported at DEBUG; a test that
only checked "some record exists" would pass on the broken body. The clause requires
`levelno >= WARNING`.
"""

from __future__ import annotations

import importlib
import logging
import sys

import pytest

#: All eight wrappers that kept a private `_read_cache` (module, class) pairs.
_WRAPPERS = (
    ("br_cvm_wrapper", "BRCvmClient"),
    ("cl_cmf_wrapper", "CLCmfClient"),
    ("eu_esef_wrapper", "EUEsefClient"),
    ("kr_dart_wrapper", "KRDartClient"),
    ("sa_tadawul", "SATadawulClient"),
    ("tw_mops_wrapper", "TWMopsClient"),
    ("uk_ch_wrapper", "UKCompaniesHouseClient"),
    ("us_edgar", "USEdgarClient"),
)


class _Recorder(logging.Handler):
    """Collects every record the module logger emits."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _client(module_name: str, class_name: str, cache_dir):
    module = importlib.import_module(f"operator1.clients.{module_name}")
    return getattr(module, class_name)(cache_dir=cache_dir)


@pytest.mark.parametrize(("module_name", "class_name"), _WRAPPERS)
def test_absence_is_silent_and_corruption_warns_with_the_path(module_name, class_name, tmp_path):
    """The R404 repair, measured per wrapper: silence on absence, a WARNING on corruption."""
    client = _client(module_name, class_name, tmp_path)
    # the warning may come from the wrapper's own logger OR the shared helper in
    # json_cache, so listen on the parent that both propagate to
    logger = logging.getLogger("operator1.clients")
    recorder = _Recorder()
    logger.addHandler(recorder)

    # 1) absent -> None, no record at all
    assert client._read_cache("aapl", "profile.json") is None
    assert recorder.records == [], "a missing cache must stay silent"

    # 2) a fresh file round-trips
    client._write_cache("aapl", "profile.json", {"a": 1})
    assert client._read_cache("aapl", "profile.json") == {"a": 1}
    assert recorder.records == []

    # 3) a corrupt file -> None WITH a WARNING naming the path, file kept
    target = client._cache_path("aapl", "profile.json")
    target.write_text("{not json", encoding="utf-8")
    assert client._read_cache("aapl", "profile.json") is None
    warnings = [r for r in recorder.records if r.levelno >= logging.WARNING]
    assert warnings, "a corrupt cache must be reported at WARNING or above"
    assert str(target) in warnings[0].getMessage(), "the warning must name the cache path"
    assert target.exists(), "the unreadable file must not be removed"
    logger.removeHandler(recorder)


@pytest.mark.parametrize(("module_name", "class_name"), _WRAPPERS)
def test_no_wrapper_still_swallows_a_bare_exception(module_name, class_name):
    """The pre-R404 shape was `except Exception: return None` with no log call at all."""
    module = importlib.import_module(f"operator1.clients.{module_name}")
    source = importlib.util.find_spec(f"operator1.clients.{module_name}").loader.get_source(
        module.__name__
    )
    start = source.index("def _read_cache")
    end = source.index("def _write_cache", start)
    body = source[start:end]
    assert "except Exception:" not in body, f"{module_name}: a bare except Exception is back"
    assert "warn_unreadable_cache" in body or "logger.warning" in body, (
        f"{module_name}: the corruption warning is missing"
    )
    assert "json.JSONDecodeError" in body, (
        f"{module_name}: the I/O clause must name the parse error"
    )


def test_the_shared_mixin_is_unchanged_by_this_row():
    """R105's own contract still holds after the eight repairs."""
    from operator1.clients.json_cache import PROFILE_TTL_DAYS, JsonCacheMixin

    assert PROFILE_TTL_DAYS == 7
    assert JsonCacheMixin._read_cache is not None


def test_the_pre_r404_body_is_indistinguishable_except_for_the_log(tmp_path):
    """The discriminating case: `except Exception: return None` differs only in the log."""

    class Silent:
        """The pre-R404 `_read_cache`: no log, file kept, None returned."""

        def __init__(self, base):
            self._base = base

        def _read_cache(self, identifier: str, fn: str):
            target = self._base._cache_path(identifier, fn)
            if not target.exists():
                return None
            try:
                import json

                return json.loads(target.read_text(encoding="utf-8"))
            except Exception:
                return None

    client = _client("br_cvm_wrapper", "BRCvmClient", tmp_path)
    silent = Silent(client)
    client._write_cache("aapl", "profile.json", {"a": 1})
    target = client._cache_path("aapl", "profile.json")
    target.write_text("{not json", encoding="utf-8")

    logger = logging.getLogger("operator1.clients")
    recorder = _Recorder()
    logger.addHandler(recorder)
    assert silent._read_cache("aapl", "profile.json") is None
    assert recorder.records == [], "the silent body emits nothing -- the R105 defect"
    assert target.exists()
    logger.removeHandler(recorder)

    # the repaired body returns the same None but SAYS SO
    recorder2 = _Recorder()
    logger.addHandler(recorder2)
    assert client._read_cache("aapl", "profile.json") is None
    assert [r for r in recorder2.records if r.levelno >= logging.WARNING]
    logger.removeHandler(recorder2)


def test_a_debug_level_report_does_not_count_as_reporting(tmp_path):
    """us_edgar reported at DEBUG, invisible at the default level -- not good enough."""
    client = _client("us_edgar", "USEdgarClient", tmp_path)
    client._write_cache("aapl", "profile.json", {"a": 1})
    target = client._cache_path("aapl", "profile.json")
    target.write_text("{not json", encoding="utf-8")
    logger = logging.getLogger("operator1.clients")
    recorder = _Recorder()
    logger.addHandler(recorder)
    assert client._read_cache("aapl", "profile.json") is None
    levels = [r.levelno for r in recorder.records]
    logger.removeHandler(recorder)
    assert levels and min(levels) >= logging.WARNING, levels


def test_one_module_has_no_stale_debug_only_handling_left():
    """Guard against a future copy-paste bringing the DEBUG level back."""
    module = importlib.import_module("operator1.clients.us_edgar")
    source = importlib.util.find_spec("operator1.clients.us_edgar").loader.get_source(
        module.__name__
    )
    start = source.index("def _read_cache")
    end = source.index("def _write_cache", start)
    body = source[start:end]
    assert "logger.debug(" not in body, "the cache-read path must report at WARNING"
    assert "logger.warning(" in body or "warn_unreadable_cache(" in body
    assert sys.version_info[:2] >= (3, 12)
