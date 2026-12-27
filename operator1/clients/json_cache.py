"""One implementation of the wrapper JSON cache (ledger R105).

WHY THIS MODULE EXISTS
----------------------
Ten wrapper clients (`au_asx`, `ca_sedar`, `ch_six`, `cn_sse`, `hk_hkex`, `in_bse`,
`mx_bmv`, `sg_sgx`, `za_jse`, `ae_dfm`) each carried a byte-identical copy of
`_cache_path` / `_read_cache` / `_write_cache`. Five more carried a second variant.

Two problems, and the second is the reason this was not left alone:

1. **Duplication is a latent divergence.** It is the same precondition that produced
   R103, where two copies of one stated formula drifted apart (one used `exp(-d/H)`,
   the other `exp(-ln2*d/H)`) and their models disagreed silently. Twenty-seven copies
   of one I/O rule is twenty-seven chances to drift.

2. **All ten copies shared a real defect.** Each `_read_cache` ended in
   `except Exception: return None`, which makes a CORRUPT cache file indistinguishable
   from an ABSENT one. A truncated or malformed JSON file therefore read as a cache
   miss: the wrapper silently refetched, the run looked fine, and the corrupted file
   stayed on disk to do it again next time. This module keeps the miss/absent
   distinction: absence returns `None` silently (normal), corruption returns `None`
   **with a warning naming the path** and removes nothing, so the operator can see it.

The methods keep their original signatures so each wrapper can delegate with a
one-line change.
"""

from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: Age in days after which a cached ``profile.json`` is treated as stale.
PROFILE_TTL_DAYS: int = 7


class JsonCacheMixin:
    """Path/read/write helpers for a per-identifier JSON cache directory.

    The using class supplies ``self._cache_dir`` (a ``Path``).
    """

    _cache_dir: Path

    def _cache_path(self, identifier: str, fn: str) -> Path:
        """Path of one cache file: ``<cache_dir>/<IDENTIFIER>/<fn>``."""
        return self._cache_dir / identifier.upper() / fn

    def _read_cache(self, identifier: str, fn: str) -> dict | None:
        """Load a cached JSON object, or ``None`` when it is absent or unusable.

        Absence is silent: a first run is not an error. **Corruption is not** -- a
        file that exists but cannot be parsed is reported, because treating it as a
        miss made the wrapper refetch and hide the problem.
        """
        p = self._cache_path(identifier, fn)
        if not p.exists():
            return None
        try:
            if (
                fn == "profile.json"
                and (date.today() - date.fromtimestamp(p.stat().st_mtime)).days > PROFILE_TTL_DAYS
            ):
                logger.debug("Cache profile stale (>%dd), refetching: %s", PROFILE_TTL_DAYS, p)
                return None
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            # NOT a silent fallback: the file is present but unreadable, so this is a
            # data problem the operator can act on. Return None so the caller refetches,
            # but say so.
            logger.warning(
                "Cache file unreadable, refetching (was reported as a plain cache miss "
                "before ledger R105): %s -- %s",
                p,
                exc,
            )
            return None

    def _write_cache(self, identifier: str, fn: str, data: dict[str, Any]) -> None:
        """Write a JSON object to the cache, creating parent directories."""
        p = self._cache_path(identifier, fn)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, default=str, indent=2), encoding="utf-8")


def warn_unreadable_cache(path: Path, exc: BaseException) -> None:
    """Report a PRESENT but unreadable cache file, and say where it is.

    Ledger R105/404: a corrupt cache file must not be indistinguishable from an absent
    one. Eight wrappers keep their own ``_read_cache`` because they carry extra
    freshness rules (``profile.json`` at 7 days, ``_financials.json`` at 30, tw_mops at
    1 day, us_edgar's "filings keep until replaced"); every one of them had
    ``except Exception: return None`` with no log call, so corruption read as a miss and
    the wrapper silently refetched. This helper is the one place that turns that
    exception into the WARNING the mixin promises -- the caller still returns ``None``
    and removes nothing.
    """
    logger.warning(
        "Cache file unreadable, refetching (was a silent miss before ledger R105): %s -- %s",
        path,
        exc,
    )
