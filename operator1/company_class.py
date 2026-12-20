"""What kind of company is this run about?

Three distinct questions were being answered by one boolean, and the result was
misleading in a way that mattered:

* ``is_private_company(cache)`` returns True when the cache holds fewer than five
  non-NaN ``close`` values -- and its own docstring admits that means *"the
  company is either private, delisted, or the OHLCV fetch failed"*. Those are
  three different situations with three different correct responses, behind one
  flag. A transient network failure reclassified a public company as private and
  switched the pipeline onto equity-value proxies.
* ``config/whale_competitors.yml`` is a mega-cap registry, but nothing in the code
  could say "this target is a whale"; the concept existed only as an if-branch
  inside ``_load_static_competitors``.
* ``get_mcap_survival_floor(market_cap)`` holds the repo's only explicit size
  tiers, buried in ``monte_carlo`` and returning a probability floor rather than a
  classification. Four other files hardcode their own notion of "mega-cap" in
  comments with no shared definition.

This module separates the three axes and gives each a name, so "what kind of
company is this?" has one answer, in one place, with a stated reason.

The three axes
--------------
``Disclosure``  does the company file financial statements?  (listed / private)
``Pricing``     do we actually hold price data for it?      (priced / unpriced)
``SizeTier``    how large is it, by market cap?             (micro .. whale)

They are independent. A listed company can be unpriced (fetch failed); a private
company is normally unpriced but that is a consequence, not a definition.

Why ``whale`` needs two conditions
----------------------------------
Market cap alone makes a purely domestic mega-cap a whale, which is not the
distinction the registry exists to draw: ``whale_competitors.yml`` carries a
``market:`` field on entries like Samsung (kr_dart) and TSMC (tw_mops) precisely
because those are *internationally* listed. ``is_whale`` therefore requires size
at or above the whale threshold **and** a market other than the target's own.

Every input already exists in the cache or the profile. Nothing here performs I/O,
so a classifier call cannot fail because a network request did -- the same rule
the static registry was written under ("Zero API calls, zero LLM calls").
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

__all__ = [
    "WHALE_THRESHOLD",
    "CompanyClass",
    "Disclosure",
    "Pricing",
    "SizeTier",
    "classify_company",
    "size_tier_for",
]


#: Market-cap floor for the whale tier. Matches the boundary
#: ``monte_carlo.get_mcap_survival_floor`` already used (``>= 200e9``), so the two
#: agree by construction rather than by coincidence.
WHALE_THRESHOLD: float = 200e9

#: Minimum non-NaN ``close`` values before a series counts as genuinely priced.
#: Preserved from ``is_private_company``, whose test this replaces.
_MIN_PRICE_ROWS: int = 5

#: Ordered tier boundaries in USD, largest first. The names and cut-offs mirror
#: ``get_mcap_survival_floor`` so a later change can point that function here
#: without moving a published number.
_SIZE_BOUNDS: tuple[tuple[float, SizeTier], ...] = ()


class Disclosure(StrEnum):
    """Whether the company files public financial statements."""

    LISTED = "listed"
    PRIVATE = "private"
    UNKNOWN = "unknown"


class Pricing(StrEnum):
    """Whether this run actually holds price data -- independent of disclosure.

    ``UNPRICED`` deliberately does not say *why*. :class:`CompanyClass.reason`
    carries that, so "private company" and "the fetch came back empty" are
    distinguishable by a reader and by a caller that wants to retry.
    """

    PRICED = "priced"
    UNPRICED = "unpriced"


class SizeTier(StrEnum):
    """Market-cap tier, after the Fama-French size-quintile framing."""

    MICRO = "micro"
    SMALL = "small"
    MID = "mid"
    LARGE = "large"
    WHALE = "whale"
    UNKNOWN = "unknown"


# Defined after the enum so the names exist.
_SIZE_BOUNDS = (
    (200e9, SizeTier.WHALE),
    (10e9, SizeTier.LARGE),
    (2e9, SizeTier.MID),
    (300e6, SizeTier.SMALL),
    (0.0, SizeTier.MICRO),
)


def size_tier_for(market_cap: float | None) -> SizeTier:
    """Classify *market_cap* (USD) into a :class:`SizeTier`.

    Returns ``UNKNOWN`` for a missing or non-positive cap rather than guessing a
    tier: an absent market cap usually means the price source failed, and
    assigning it ``micro`` would make a fetch failure look like a small company.
    """
    if market_cap is None:
        return SizeTier.UNKNOWN
    try:
        cap = float(market_cap)
    except (TypeError, ValueError):
        return SizeTier.UNKNOWN
    if not (cap > 0):
        return SizeTier.UNKNOWN
    for bound, tier in _SIZE_BOUNDS:
        if cap >= bound:
            return tier
    return SizeTier.UNKNOWN


@dataclass(frozen=True)
class CompanyClass:
    """The three axes, plus the reason they were resolved this way.

    ``reason`` is required rather than optional. Every silent-classification
    defect in this repo -- ``return_5d`` never forecast, ``lstm_enabled`` never
    read, the industry string computed and discarded -- was invisible because
    nothing stated its basis. One clause makes the basis inspectable.
    """

    disclosure: Disclosure
    pricing: Pricing
    size: SizeTier
    is_whale: bool
    reason: str
    market_id: str = ""
    market_cap: float | None = None

    @property
    def uses_proxies(self) -> bool:
        """True when the pipeline should fall back to statement-derived proxies.

        This is what ``is_private_company`` was really being asked. Naming it
        separately means the call site can keep its meaning while the confusing
        name goes away.
        """
        return self.pricing is Pricing.UNPRICED

    def describe(self) -> str:
        """One line for a log or a profile section."""
        cap = f"${self.market_cap / 1e9:.1f}B" if self.market_cap else "cap unknown"
        return (
            f"{self.disclosure.value}/{self.pricing.value}/{self.size.value} "
            f"({cap}){' [whale]' if self.is_whale else ''} -- {self.reason}"
        )


def _price_rows(cache: pd.DataFrame | None) -> int:
    """Count non-NaN ``close`` values, or 0 when there is no close column."""
    if cache is None or "close" not in getattr(cache, "columns", ()):
        return 0
    return int(cache["close"].notna().sum())


def _market_cap(cache: pd.DataFrame | None, profile: dict[str, Any] | None) -> float | None:
    """Latest market cap from the cache, falling back to the profile.

    The cache is preferred because it is per-day and therefore the value the
    models actually saw; the profile is the fallback used by
    ``fix-shares-outstanding-market-cap-missing-from-cache...md``.
    """
    if cache is not None and "market_cap" in getattr(cache, "columns", ()):
        series = cache["market_cap"].dropna()
        if len(series) > 0:
            value = float(series.iloc[-1])
            if value > 0:
                return value
    if profile:
        for key in ("market_cap", "marketCap"):
            raw = profile.get(key)
            if raw is None:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                # INTENTIONAL: market_cap cell not numeric; skipped rather than stored as 0.
                continue
            if value > 0:
                return value
    return None


def classify_company(
    cache: pd.DataFrame | None = None,
    *,
    profile: dict[str, Any] | None = None,
    market_id: str = "",
    peer_markets: tuple[str, ...] = (),
) -> CompanyClass:
    """Answer all three axes for this run, with a stated reason.

    Parameters
    ----------
    cache:
        Daily cache. Only ``close`` and ``market_cap`` are read.
    profile:
        Target profile, used for ``market_cap`` when the cache has none.
    market_id:
        The market this company is listed on, e.g. ``us_sec_edgar``.
    peer_markets:
        Markets of the peer set. ``is_whale`` is true when the company clears the
        cap threshold **and** any peer sits in a different market -- the
        international condition the registry's ``market:`` field was carrying
        while nothing read it.
    """
    rows = _price_rows(cache)
    pricing = Pricing.PRICED if rows >= _MIN_PRICE_ROWS else Pricing.UNPRICED

    cap = _market_cap(cache, profile)
    size = size_tier_for(cap)

    # Disclosure is inferred from pricing only as a LAST resort, and said so.
    # Explicit signals win: a profile may state it, and an absent close column
    # with statements present is the private-company shape.
    declared = ""
    if profile:
        declared = str(profile.get("disclosure", "") or profile.get("company_type", "")).lower()
    if declared in {"private", "unlisted"}:
        disclosure = Disclosure.PRIVATE
        disclosure_basis = "declared in the profile"
    elif pricing is Pricing.PRICED:
        disclosure = Disclosure.LISTED
        disclosure_basis = f"priced ({rows} close values), so it trades"
    else:
        disclosure = Disclosure.UNKNOWN
        disclosure_basis = (
            "no price data, and nothing declared it private -- could be private, "
            "delisted, or a failed fetch"
        )

    other_markets = {m for m in peer_markets if m and m != market_id}
    international = bool(other_markets)
    is_whale = size is SizeTier.WHALE and international

    if size is SizeTier.UNKNOWN:
        size_basis = "market cap unavailable"
    elif size is SizeTier.WHALE and not international:
        size_basis = (
            f"whale-sized but not international (peers only in {market_id or 'its own market'})"
        )
    elif size is SizeTier.WHALE:
        size_basis = (
            f"whale-sized and international (also listed in {', '.join(sorted(other_markets))})"
        )
    else:
        size_basis = f"{size.value}-cap"

    reason = f"{disclosure_basis}; {size_basis}"

    result = CompanyClass(
        disclosure=disclosure,
        pricing=pricing,
        size=size,
        is_whale=is_whale,
        reason=reason,
        market_id=market_id,
        market_cap=cap,
    )
    logger.debug("Company classification: %s", result.describe())
    return result
