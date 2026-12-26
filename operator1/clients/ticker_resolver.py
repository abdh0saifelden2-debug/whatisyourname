"""Resolve a bare ticker to a market and country, so the user only types the ticker.

Why this exists
---------------
`main.py` used to require `--market` **and** `--company`, and the market was the only source of
the country used throughout the pipeline (`yfinance_backed.yf_get_profile` writes
`"country": country_code` straight from the caller's market). So the *user* was the source of
truth for country. This module derives it from the ticker instead, and — crucially — records
*which* source it used.

The two sources, and why the order matters
------------------------------------------
1. **`yfinance`** (`info["country"]`): per-company and authoritative. Verified live during
   planning: `AAPL -> United States`, `7203.T -> Japan`, `NESN.SW -> Switzerland`.
2. **`dataset`** (the suffix map in `config/ticker_suffixes.yml`): offline, derived from the
   community dataset `Tejashv-dev/AllStocks` (24,144 rows, 98.1% covered by the map). It infers
   the country from the **listing venue**, which is a *proxy*: a company can be listed on one
   exchange and domiciled elsewhere.

Because (2) is a proxy and (1) is a fact, `yfinance` always wins when it is reachable, and the
result carries `source` so a caller (and a report reader) can tell the two apart. A proxy must
never silently outrank a fact.

Nothing here guesses. A ticker neither source can place returns `source="unresolved"`, and the
caller falls back to asking — which is the behaviour the old code had unconditionally.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from operator1.rust_extension import rust_extension

logger = logging.getLogger(__name__)

#: Resolved the way every other config consumer in this repo does it (`scoring_weights`,
#: `hedge_fund.helpers`): an explicit path from the package root, not a bare filename.
_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent / "config" / "ticker_suffixes.yml"

#: Yahoo's `info["exchange"]` codes mapped to `MARKETS` keys. Measured from live probes during
#: implementation (`AAPL->NMS`, `7203.T->JPX`, `NESN.SW->EBS`, `0700.HK->HKG`, `BABA->NYQ`) plus
#: the well-known Yahoo code set. This is the column that decides which venue the shares trade on,
#: and therefore which PIT client can fetch them -- the domicile country must NOT decide that.
#: Company domicile NAME -> ISO-2, so `country_code` describes the SAME thing as `country`.
#:
#: BUG FOUND BY MEASUREMENT: `country` comes from yfinance (the DOMICILE, e.g. "China" for
#: Tencent) while `country_code` was taken from the resolved MARKET (the VENUE, e.g. "HK" for
#: HKG). That made the pair self-contradictory -- `country="China", country_code="HK"` -- and a
#: consumer reading them together could not tell which question was being answered. The code now
#: follows the Domicile NAME; the venue is separately reported as `market_id`/`exchange`.
#:
#: Deliberately small: the names yfinance returns are a closed set, and an unknown name yields an
#: empty code rather than a guess.
_COUNTRY_NAME_TO_ISO2: dict[str, str] = {
    "united states": "US",
    "united kingdom": "GB",
    "japan": "JP",
    "china": "CN",
    "hong kong": "HK",
    "south korea": "KR",
    "korea": "KR",
    "taiwan": "TW",
    "india": "IN",
    "brazil": "BR",
    "canada": "CA",
    "australia": "AU",
    "singapore": "SG",
    "switzerland": "CH",
    "germany": "DE",
    "france": "FR",
    "netherlands": "NL",
    "spain": "ES",
    "italy": "IT",
    "mexico": "MX",
    "south africa": "ZA",
    "chile": "CL",
    "saudi arabia": "SA",
    "united arab emirates": "AE",
    "ireland": "IE",
    "sweden": "SE",
    "norway": "NO",
    "denmark": "DK",
    "finland": "FI",
    "belgium": "BE",
    "austria": "AT",
    "poland": "PL",
    "israel": "IL",
    "cayman islands": "KY",
    "bermuda": "BM",
    "luxembourg": "LU",
    "new zealand": "NZ",
    "russia": "RU",
    "indonesia": "ID",
    "malaysia": "MY",
    "thailand": "TH",
    "philippines": "PH",
    "vietnam": "VN",
    "turkey": "TR",
    "greece": "GR",
    "portugal": "PT",
}

_VENUE_CODE_TO_MARKET: dict[str, str] = {
    # United States (Yahoo uses several MIC-ish codes for US venues)
    "NMS": "us_sec_edgar",  # NASDAQ Global Select
    "NGM": "us_sec_edgar",  # NASDAQ Global Market
    "NCM": "us_sec_edgar",  # NASDAQ Capital Market
    "NYQ": "us_sec_edgar",  # NYSE
    "NYE": "us_sec_edgar",
    "PCX": "us_sec_edgar",  # NYSE Arca
    "ASE": "us_sec_edgar",  # NYSE American
    "BTS": "us_sec_edgar",  # BATS
    "PNK": "",  # OTC Pink: no PIT market of ours
    # Japan
    "JPX": "jp_jquants",
    "TYO": "jp_jquants",
    # United Kingdom
    "LSE": "uk_companies_house",
    "LON": "uk_companies_house",
    # Switzerland
    "EBS": "ch_six",
    "VTX": "ch_six",
    # Hong Kong
    "HKG": "hk_hkex",
    "HKSE": "hk_hkex",
    # Korea
    "KSC": "kr_dart",
    "KOE": "kr_dart",
    # Taiwan
    "TAI": "tw_mops",
    "TWO": "tw_mops",
    # China
    "SHH": "cn_sse",
    "SHZ": "cn_sse",
    # Canada
    "TOR": "ca_sedar",
    "TSX": "ca_sedar",
    "CVE": "ca_sedar",
    # Australia
    "ASX": "au_asx",
    # India
    "NSI": "in_bse",
    "BSE": "in_bse",
    # Brazil
    "SAO": "br_cvm",
    # Mexico
    "MEX": "mx_bmv",
    # South Africa
    "JNB": "za_jse",
    # Singapore
    "SES": "sg_sgx",
    # Germany
    "GER": "de_esef",
    "FRA": "de_esef",
    "ETR": "de_esef",
    # France / Netherlands / Spain
    "PAR": "fr_esef",
    "AMS": "nl_esef",
    "MCE": "es_esef",
}

__all__ = ["TickerResolution", "load_suffix_map", "resolve_ticker", "split_suffix"]


@dataclass
class TickerResolution:
    """What a ticker resolved to, and how confidently.

    ``source`` is the honesty field:
    * ``"yfinance"``   -- the company's own metadata (authoritative domicile)
    * ``"dataset"``    -- inferred from the listing-venue suffix (a proxy)
    * ``"explicit"``   -- the caller supplied the market; nothing was inferred
    * ``"unresolved"`` -- neither source could place it; ``market_id`` is ""
    """

    ticker: str = ""
    market_id: str = ""
    country: str = ""
    country_code: str = ""
    exchange: str = ""
    name: str = ""
    source: str = "unresolved"

    @property
    def resolved(self) -> bool:
        return bool(self.market_id)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "market_id": self.market_id,
            "country": self.country,
            "country_code": self.country_code,
            "exchange": self.exchange,
            "name": self.name,
            "source": self.source,
            "resolved": self.resolved,
        }


def load_suffix_map() -> dict[str, str]:
    """Load the suffix -> market map from config, tolerating a missing/broken file.

    Returns an empty dict on failure rather than raising: a config problem must degrade the
    offline path, not stop a run that could still resolve via yfinance.
    """
    try:
        from operator1.config_loader import load_yaml_strict

        if not _CONFIG_PATH.exists():
            logger.debug("Ticker suffix config not found at %s", _CONFIG_PATH)
            return {}
        cfg = load_yaml_strict(_CONFIG_PATH) or {}
        mapping = cfg.get("suffix_to_market") or {}
        return {str(k): str(v) for k, v in mapping.items()}
    except Exception as exc:
        logger.debug("Ticker suffix map unavailable: %s", exc)
        return {}


_SUFFIX_CACHE: frozenset[str] | None = None


def _KNOWN_SUFFIXES() -> frozenset[str]:
    """The suffixes the config map actually knows, ignoring the two US spellings.

    Cached: `split_suffix` is called for every resolution, and re-reading and re-parsing YAML on
    each call would put file I/O on the hot path for no benefit (the config does not change during
    a run).
    """
    global _SUFFIX_CACHE
    if _SUFFIX_CACHE is None:
        keys = load_suffix_map().keys()
        _SUFFIX_CACHE = frozenset(k for k in keys if k.startswith("."))
    return _SUFFIX_CACHE


def split_suffix(ticker: str) -> tuple[str, str]:
    """Split `7203.T` into `("7203", ".T")`; a bare `AAPL` gives `("AAPL", "")`.

    Two conditions, both required (ledger R242):

    1. Only the LAST dot separates the suffix, because symbols can legitimately contain
       dots (`BRK.B`) while a Yahoo suffix is always the final `.<letters>` group.
    2. The split happens **only when that suffix is one `config/ticker_suffixes.yml` maps
       to a venue**. An unknown tail leaves the ticker whole, so `BRK.B` stays `BRK.B` and
       `BRK.B.US` stays `BRK.B.US` (`.US` is not in the map: US tickers carry no Yahoo
       suffix). Leaving it whole is the safe direction -- the caller then falls through to
       yfinance rather than sending a truncated symbol to a venue lookup.

    Condition 2 was only in the comment below, not here, so this docstring described a
    rule that would split `BRK.B.US` at `.US`. The clause in
    `tests/test_contracts_ticker_resolver.py` pins both.
    """
    # R223: the Rust port is primary when installed; the body below is the
    # fallback and kept behaviourally identical. The known-suffix set stays here
    # (it comes from config/ticker_suffixes.yml) and is passed in.
    _rust = rust_extension()
    if _rust is not None:
        head, suffix = _rust.split_suffix(ticker or "", _KNOWN_SUFFIXES())
        return head, suffix

    t = (ticker or "").strip().upper()
    if "." not in t:
        return t, ""
    head, _, tail = t.rpartition(".")
    suffix = f".{tail}"
    # Only split on a suffix we ACTUALLY map to a venue. Splitting on "any short alpha group"
    # mangled `BRK.B` into ("BRK", ".B"), which silently changed the symbol -- caught by
    # `test_split_suffix[brk.b]`. An unknown tail (".B") leaves the ticker whole, and the caller
    # then falls through to yfinance, which is the safe direction.
    if suffix in _KNOWN_SUFFIXES():
        return head, suffix
    return t, ""


def _from_market_registry(market_id: str) -> tuple[str, str, str]:
    """(country, country_code, exchange) for a market id, or empty strings."""
    try:
        from operator1.clients.pit_registry import get_market

        info = get_market(market_id)
        if info is None:
            return "", "", ""
        return (
            getattr(info, "country", "") or "",
            getattr(info, "country_code", "") or "",
            getattr(info, "exchange", "") or "",
        )
    except Exception as exc:
        logger.debug("Market registry lookup failed for %s: %s", market_id, exc)
        return "", "", ""


def _try_yfinance(ticker: str) -> TickerResolution | None:
    """Ask yfinance for the company's own country. Returns None when unavailable."""
    # Yahoo spells CLASS SHARES with a hyphen, not a dot: `BRK-B`, not `BRK.B`. Verified live --
    # `yf.Ticker("BRK.B").info` returns nothing at all while `BRK-B` returns
    # `country="United States", name="Berkshire Hathaway Inc. New"`. Ticker-only entry must accept
    # the form a human types, so the dotted spelling is retried as the hyphenated one.
    _candidates = [ticker]
    if "." in ticker:
        _candidates.append(ticker.replace(".", "-"))

    info: dict = {}
    try:
        import yfinance as yf

        for _candidate in _candidates:
            info = yf.Ticker(_candidate).info or {}
            if info.get("country"):
                break
    except Exception as exc:
        logger.debug("yfinance profile unavailable for %s: %s", ticker, exc)
        return None

    country = info.get("country") or ""
    if not country:
        return None

    # Domicile and LISTING VENUE are different things, and the market must come from the venue.
    #
    # BUG FOUND BY MEASUREMENT: an earlier version matched the market by `country` alone, so
    # `0700.HK` (Tencent) resolved to `cn_sse` because yfinance reports its DOMICILE as "China"
    # -- while the shares actually trade on HKG. `BABA` did the same (domicile China, listed NYQ).
    # PIT data must be fetched from the venue the shares trade on, so the venue decides the
    # market and the domicile only supplies the country. Verified live:
    #   0700.HK -> country='China', exchange='HKG'   (must be hk_hkex)
    #   BABA    -> country='China', exchange='NYQ'   (must be us_sec_edgar)
    market_id = ""
    country_code = ""
    exchange = info.get("exchange") or ""

    # 1. Venue first. `info["exchange"]` is a Yahoo code (NMS, NYQ, HKG, JPX, EBS), and those are
    #    a closed vocabulary, so they are mapped explicitly rather than by substring.
    market_id = _VENUE_CODE_TO_MARKET.get(str(exchange).strip().upper(), "")

    # 2. Fall back to the domicile ONLY when the venue is unknown, and only for a market whose
    #    registry country matches. This keeps the country the user asked for even when the venue
    #    code is unfamiliar, without letting domicile override a known venue.
    if not market_id:
        try:
            from operator1.clients.pit_registry import MARKETS

            for mid, minfo in MARKETS.items():
                if (minfo.country or "").strip().lower() == country.strip().lower():
                    market_id = mid
                    break
        except Exception as exc:
            logger.debug("Registry scan failed while matching %r: %s", country, exc)

    # The country CODE must describe the same thing as the country NAME (the domicile), so a
    # consumer reading the pair is not misled. The venue is reported separately via
    # `market_id`/`exchange`.
    country_code = _COUNTRY_NAME_TO_ISO2.get(country.strip().lower(), "")
    if not country_code and market_id:
        # Domicile name unknown (or yfinance gave only a code): fall back to the venue's country
        # so the field is at worst a venue proxy rather than empty -- and `source` still says so.
        try:
            from operator1.clients.pit_registry import get_market

            _minfo = get_market(market_id)
            country_code = getattr(_minfo, "country_code", "") if _minfo else ""
        except Exception:
            country_code = ""

    return TickerResolution(
        ticker=ticker,
        market_id=market_id,
        country=country,
        country_code=country_code,
        exchange=exchange,
        name=info.get("longName") or info.get("shortName") or "",
        source="yfinance",
    )


def resolve_ticker(
    ticker: str, *, market_override: str = "", allow_network: bool = True
) -> TickerResolution:
    """Resolve a ticker to a market and country.

    Order (deliberate, see the module docstring):
      0. an explicit ``market_override`` wins outright -- the user knows better than both sources
      1. yfinance ``info['country']`` -- a fact about the company
      2. the suffix map -- an offline proxy from the listing venue
      3. ``unresolved`` -- never a guess
    """
    t = (ticker or "").strip().upper()

    if market_override:
        country, cc, exch = _from_market_registry(market_override)
        return TickerResolution(
            ticker=t,
            market_id=market_override,
            country=country,
            country_code=cc,
            exchange=exch,
            source="explicit",
        )

    if not t:
        return TickerResolution(ticker="")

    if allow_network:
        resolved = _try_yfinance(t)
        if resolved is not None:
            # A yfinance answer is a FACT and is returned even when its country maps to no market
            # we support (e.g. "Cayman Islands" for an HK-listed company). BUG FOUND BY TEST:
            # an earlier version required `resolved.market_id`, so an unmappable-but-true country
            # was discarded and the LISTING-VENUE PROXY won -- exactly the inversion this module
            # exists to prevent. When the market is empty the caller still has the true country
            # and can be told the market is unresolved.
            return resolved

    # Offline / fallback: infer from the listing-venue suffix.
    #
    # BUG FOUND BY TEST: `split_suffix` returns ("ZZZZ.XX", "") for an unknown suffix, and "" is
    # the legitimate US convention -- so an unrecognisable ticker was silently resolved to
    # `us_sec_edgar`/United States. The empty suffix must only mean "US" when the ticker really has
    # NO suffix. If it HAS a dot we did not recognise, we know nothing and must say so.
    _symbol, suffix = split_suffix(t)
    if "." in t and not suffix:
        return TickerResolution(ticker=t)

    mapping = load_suffix_map()
    market_id = mapping.get(suffix, "")
    if market_id:
        country, cc, exch = _from_market_registry(market_id)
        return TickerResolution(
            ticker=t,
            market_id=market_id,
            country=country,
            country_code=cc,
            exchange=exch,
            source="dataset",
        )

    # yfinance knew the country but no market matched it: return that rather than nothing, and
    # be explicit that it did not resolve to a market.
    if allow_network:
        partial = _try_yfinance(t)
        if partial is not None:
            return partial

    return TickerResolution(ticker=t)
