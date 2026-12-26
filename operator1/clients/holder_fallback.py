"""One MarketScreener holders fallback, shared by 16 wrappers (ledger R110).

WHY THIS MODULE EXISTS
----------------------
Sixteen market wrappers each carried a **byte-identical** 20-line block inside their
own ``get_holders()``:

    if not holders:
        try:
            from operator1.clients.marketscreener import fetch_shareholders
            company_name = <profile name or identifier>
            ms_holders = fetch_shareholders(company_name)
            if ms_holders:
                holders.extend(ms_holders)
                logger.info("%s holders for %s: %d from MarketScreener (fallback)", ...)
        except Exception as exc:
            logger.debug("MarketScreener fallback failed for %s: %s", identifier, exc)

Measured before extraction: all 16 `ast.unparse` bodies hashed to one value
(`fa68e8296b`), while the surrounding `get_holders` bodies were 16 distinct
implementations -- so the per-market logic is genuinely per-market and only the
FALLBACK was copied. It reads `self._read_cache` and `self.market_id`; nothing in it
is wrapper-specific.

This is the R103/R105 precondition for the third time in this engagement: copies of one
rule that happen to agree today. R103 is the proof that they stop agreeing -- two
copies of a half-life formula drifted and their models disagreed silently. A 16-way
copy is 16 chances to drift, and a fix to the fallback would otherwise have to be
applied 16 times.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def append_marketscreener_holders(
    holders: list[dict[str, Any]],
    identifier: str,
    *,
    cache_reader: Any = None,
    market_id: str = "",
) -> list[dict[str, Any]]:
    """Append MarketScreener's institutional holders when the native path found none.

    Called only when ``holders`` is empty. The company name comes from the cached
    ``profile.json`` when a reader is available, falling back to the identifier.

    ``cache_reader`` is passed as a callable (``self._read_cache``) rather than the
    wrapper object, so this module needs no knowledge of the wrapper hierarchy -- the
    original block used ``hasattr(self, "_read_cache")`` for the same reason.
    """
    if holders:
        return holders

    try:
        from operator1.clients.marketscreener import fetch_shareholders

        company_name = ""
        if cache_reader is not None:
            profile = cache_reader(identifier, "profile.json")
            if profile:
                company_name = profile.get("name", "")
        if not company_name:
            company_name = identifier

        ms_holders = fetch_shareholders(company_name)
        if ms_holders:
            holders.extend(ms_holders)
            logger.info(
                "%s holders for %s: %d from MarketScreener (fallback)",
                market_id,
                identifier,
                len(ms_holders),
            )
    except Exception as exc:
        logger.debug("MarketScreener fallback failed for %s: %s", identifier, exc)

    return holders
