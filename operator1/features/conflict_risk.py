"""War/conflict risk assessment for companies and countries.

Flags companies and their countries when affected by armed conflict, war,
sanctions, or geopolitical instability. Integrates into the survival
analysis framework -- a company in a war-affected country faces existential
risk that financial-only survival models do not capture.

Data sources (all free):
  1. UCDP GED API -- academic-grade conflict event data (no key)
  2. World Bank FCS list -- official fragile/conflict state classification
  3. Major sanctions lists -- OFAC/EU hardcoded country lists
  4. GDELT -- real-time news-based conflict monitoring (no key)

Top-level entry point:
    ``assess_conflict_risk(country_iso2, company_name=None)``

Output columns added to the daily cache:
  - ``country_conflict_flag``: 1 if active conflict in country
  - ``company_conflict_flag``: 1 if company directly affected
  - ``conflict_intensity_score``: 0.0 (peace) to 1.0 (active war)
  - ``sanctions_flag``: 1 if country under major sanctions
  - ``conflict_type``: none / low_intensity / civil_war / interstate_war
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import requests

from operator1.scoring_weights import get_weight

if TYPE_CHECKING:
    import pd

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------


@dataclass
class ConflictRiskResult:
    """Container for war/conflict risk assessment."""

    country_iso2: str = ""

    # Flags
    country_conflict_flag: bool = False
    company_conflict_flag: bool = False
    sanctions_flag: bool = False
    fragile_state_flag: bool = False

    # Scores
    conflict_intensity_score: float = 0.0  # 0.0 = peace, 1.0 = active war
    conflict_type: str = "none"  # none, low_intensity, civil_war, interstate_war, sanctions

    # Event-level detail (from UCDP)
    recent_events_30d: int = 0
    recent_events_90d: int = 0
    recent_fatalities_30d: int = 0
    recent_fatalities_90d: int = 0
    conflict_trend: str = "stable"  # escalating, stable, de-escalating

    # News-based (from GDELT)
    news_conflict_mentions_7d: int = 0
    news_conflict_tone: float = 0.0

    # Metadata
    data_sources_used: list[str] = field(default_factory=list)
    assessment_date: str = ""
    confidence: float = 0.0  # 0-1, based on data availability
    errors: list[str] = field(default_factory=list)

    # Availability of the two API-backed dimensions. False means the source did
    # not answer (skipped, rate-limited or errored), so its zero in the score is
    # an absence, not a measured peace. The static flags need no API and are
    # always available, so at least one dimension always contributes.
    # See `_compute_intensity_score` for the exclude-and-renormalise treatment.
    ucdp_data_available: bool = False
    gdelt_data_available: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict for profile storage."""
        return {
            "country_iso2": self.country_iso2,
            "country_conflict_flag": self.country_conflict_flag,
            "company_conflict_flag": self.company_conflict_flag,
            "sanctions_flag": self.sanctions_flag,
            "fragile_state_flag": self.fragile_state_flag,
            "conflict_intensity_score": round(self.conflict_intensity_score, 3),
            "conflict_type": self.conflict_type,
            "recent_events_30d": self.recent_events_30d,
            "recent_events_90d": self.recent_events_90d,
            "recent_fatalities_30d": self.recent_fatalities_30d,
            "recent_fatalities_90d": self.recent_fatalities_90d,
            "conflict_trend": self.conflict_trend,
            "news_conflict_mentions_7d": self.news_conflict_mentions_7d,
            "news_conflict_tone": round(self.news_conflict_tone, 3),
            "data_sources_used": self.data_sources_used,
            "ucdp_data_available": self.ucdp_data_available,
            "gdelt_data_available": self.gdelt_data_available,
            "assessment_date": self.assessment_date,
            "confidence": round(self.confidence, 2),
        }


# ---------------------------------------------------------------------------
# Static lists (updated periodically)
# ---------------------------------------------------------------------------

# World Bank FCS (Fragile and Conflict-affected Situations) list 2024-2025.
# Source: https://www.worldbank.org/en/topic/fragilityconflictviolence/brief/harmonized-list-of-fragile-situations
# ISO-2 codes for countries classified as fragile/conflict-affected.
FRAGILE_CONFLICT_STATES: set[str] = {
    "AF",  # Afghanistan
    "BF",  # Burkina Faso
    "BI",  # Burundi
    "CF",  # Central African Republic
    "TD",  # Chad
    "KM",  # Comoros
    "CD",  # DR Congo
    "ER",  # Eritrea
    "ET",  # Ethiopia
    "GN",  # Guinea
    "GW",  # Guinea-Bissau
    "HT",  # Haiti
    "IQ",  # Iraq
    "LB",  # Lebanon
    "LY",  # Libya
    "ML",  # Mali
    "MZ",  # Mozambique
    "MM",  # Myanmar
    "NE",  # Niger
    "NG",  # Nigeria
    "KP",  # North Korea
    "PS",  # Palestine
    "PG",  # Papua New Guinea
    "SO",  # Somalia
    "SS",  # South Sudan
    "SD",  # Sudan
    "SY",  # Syria
    "TL",  # Timor-Leste
    "VE",  # Venezuela
    "YE",  # Yemen
    "ZW",  # Zimbabwe
}

# Countries under major international sanctions (US OFAC + EU combined).
# These are country-wide or comprehensive sanctions programs.
SANCTIONED_COUNTRIES: set[str] = {
    "CU",  # Cuba -- US comprehensive sanctions
    "IR",  # Iran -- US + EU comprehensive sanctions
    "KP",  # North Korea -- US + EU + UN comprehensive sanctions
    "SY",  # Syria -- US + EU sanctions
    "RU",  # Russia -- US + EU extensive sanctions (since 2022)
    "BY",  # Belarus -- US + EU sanctions (since 2020)
    "VE",  # Venezuela -- US sector sanctions
    "MM",  # Myanmar -- US + EU targeted sanctions
    "SD",  # Sudan -- US comprehensive sanctions (partial lift)
    "SS",  # South Sudan -- US targeted sanctions
    "SO",  # Somalia -- US targeted sanctions
    "YE",  # Yemen -- US targeted sanctions (Houthis)
    "AF",  # Afghanistan -- Taliban sanctions
}

# Countries with active interstate or major civil wars (as of 2024-2025).
# Continuously updated; these are the most severe ongoing conflicts.
ACTIVE_WAR_COUNTRIES: set[str] = {
    "UA",  # Ukraine -- Russia-Ukraine war (since 2022)
    "PS",  # Palestine -- Israel-Palestine conflict
    "IL",  # Israel -- active military operations
    "SD",  # Sudan -- civil war (since 2023)
    "MM",  # Myanmar -- civil war (since 2021)
    "SY",  # Syria -- ongoing civil war
    "YE",  # Yemen -- civil war + Houthi conflict
    "ET",  # Ethiopia -- Tigray/Amhara conflicts
    "SO",  # Somalia -- Al-Shabaab insurgency
}

# Conflict start dates for time-varying historical flags.
# Before these dates, the country was relatively peaceful and the
# conflict flag should be 0 in the daily cache.
CONFLICT_START_DATES: dict[str, str] = {
    "UA": "2022-02-24",  # Russia-Ukraine full-scale invasion
    "PS": "2023-10-07",  # Israel-Palestine escalation
    "IL": "2023-10-07",  # Israel military operations post Oct 7
    "SD": "2023-04-15",  # Sudan RSF vs SAF civil war
    "MM": "2021-02-01",  # Myanmar military coup + civil war
    "ET": "2020-11-04",  # Tigray war start (Amhara ongoing)
    "SY": "2011-03-15",  # Syrian civil war (long-running)
    "YE": "2014-09-21",  # Houthi takeover of Sana'a
    "SO": "2006-12-24",  # Al-Shabaab insurgency (long-running)
}

# ISO-2 to UCDP country ID mapping (for major markets).
_ISO2_TO_UCDP_ID: dict[str, int] = {
    "AF": 700,
    "IQ": 645,
    "SY": 652,
    "YE": 679,
    "LY": 620,
    "UA": 369,
    "RU": 365,
    "IL": 666,
    "PS": 6661,
    "ET": 530,
    "SD": 625,
    "SS": 626,
    "MM": 775,
    "SO": 520,
    "NG": 475,
    "ML": 432,
    "BF": 439,
    "CD": 490,
    "CF": 482,
    "MZ": 541,
    "CO": 100,
    # Tier 1+2 market countries (expected low/zero conflict)
    "US": 2,
    "GB": 200,
    "JP": 740,
    "KR": 732,
    "TW": 713,
    "BR": 140,
    "CL": 155,
    "IN": 750,
    "CN": 710,
    "HK": 7101,
    "AU": 900,
    "SG": 830,
    "ZA": 560,
    "SA": 670,
    "AE": 696,
    "DE": 255,
    "FR": 220,
    "CA": 20,
    "CH": 225,
    "MX": 70,
    # EU ESEF market countries
    "ES": 230,
    "IT": 325,
    "NL": 210,
    "SE": 380,
    "EU": 2551,  # EU aggregate (uses DE as proxy)
}

# ISO-2 to country name for GDELT queries
_ISO2_TO_NAME: dict[str, str] = {
    "AF": "Afghanistan",
    "IQ": "Iraq",
    "SY": "Syria",
    "YE": "Yemen",
    "UA": "Ukraine",
    "RU": "Russia",
    "IL": "Israel",
    "PS": "Palestine",
    "ET": "Ethiopia",
    "SD": "Sudan",
    "SS": "South Sudan",
    "MM": "Myanmar",
    "SO": "Somalia",
    "NG": "Nigeria",
    "LY": "Libya",
    "ML": "Mali",
    "US": "United States",
    "GB": "United Kingdom",
    "JP": "Japan",
    "KR": "South Korea",
    "TW": "Taiwan",
    "BR": "Brazil",
    "CL": "Chile",
    "IN": "India",
    "CN": "China",
    "HK": "Hong Kong",
    "AU": "Australia",
    "SG": "Singapore",
    "ZA": "South Africa",
    "SA": "Saudi Arabia",
    "AE": "UAE",
    "DE": "Germany",
    "FR": "France",
    "CA": "Canada",
    "CH": "Switzerland",
    "MX": "Mexico",
    "ES": "Spain",
    "IT": "Italy",
    "NL": "Netherlands",
    "SE": "Sweden",
    "EU": "European Union",
    "BF": "Burkina Faso",
    "CD": "Congo",
    "CF": "Central African Republic",
    "MZ": "Mozambique",
    "VE": "Venezuela",
    "IR": "Iran",
    "KP": "North Korea",
    "CU": "Cuba",
    "BY": "Belarus",
    "LB": "Lebanon",
    "HT": "Haiti",
}


# ---------------------------------------------------------------------------
# UCDP GED client (bulk CSV download + API fallback)
# ---------------------------------------------------------------------------

_UCDP_API_BASE = "https://ucdpapi.pcr.uu.se/api/gedevents/24.0.10"

# Candidate GED CSV: freely downloadable without authentication.
# Updated regularly with the most recent conflict events (~1-2 months lag).
# ~1.2 MB covering ~1,700 events globally per release.
_UCDP_CANDIDATE_CSV_URL = "https://ucdp.uu.se/downloads/candidateged/GEDEvent_v26_0_1.csv"

# Module-level cache for the bulk CSV (avoid re-downloading per country)
_ucdp_csv_cache: pd.DataFrame | None = None
_ucdp_csv_cache_time: float = 0.0
_UCDP_CSV_TTL = 86400  # 24 hours


def _fetch_ucdp_csv() -> pd.DataFrame:
    """Download and cache the UCDP candidate GED CSV (no auth needed).

    Returns a DataFrame with columns: country_id, country, date_start,
    type_of_violence, best (fatalities), etc.
    """
    import time

    import pandas as pd

    global _ucdp_csv_cache, _ucdp_csv_cache_time

    now = time.time()
    if _ucdp_csv_cache is not None and (now - _ucdp_csv_cache_time) < _UCDP_CSV_TTL:
        return _ucdp_csv_cache

    try:
        resp = requests.get(_UCDP_CANDIDATE_CSV_URL, timeout=30)
        resp.raise_for_status()
        from io import StringIO

        df = pd.read_csv(StringIO(resp.text), low_memory=False)
        _ucdp_csv_cache = df
        _ucdp_csv_cache_time = now
        logger.info("UCDP candidate CSV: %d events loaded", len(df))
        return df
    except Exception as exc:
        logger.debug("UCDP CSV download failed: %s", exc)
        return _ucdp_csv_cache if _ucdp_csv_cache is not None else pd.DataFrame()


def _fetch_ucdp_events(
    country_iso2: str,
    days: int = 365,
    api_key: str = "",
) -> list[dict[str, Any]] | None:
    """Fetch recent conflict events from UCDP.

    Strategy:
    1. Try the bulk CSV download (free, no auth, ~1.2 MB cached 24h)
    2. Fall back to the UCDP GED API (needs UCDP_API_KEY since 2025)
    3. Return None if both fail (static lists still provide baseline
       classification)

    Parameters
    ----------
    country_iso2:
        ISO-2 country code.
    days:
        How many days back to search.
    api_key:
        Optional UCDP API key for authenticated API access.

    Returns
    -------
    List of UCDP event dicts with fields like type_of_violence,
    best (fatalities), date_start, etc., or ``None`` on failure.

    ``None`` on failure, **not** an empty list
    ------------------------------------------
    The previous contract returned ``[]`` both when a country genuinely had no
    events AND when every fetch path failed. Those are opposite facts: the first
    is measured peace, the second is no measurement at all, and downstream scored
    them identically -- a failed UCDP call contributed a zero that asserted
    peace. ``None`` now means "not measured"; ``[]`` still means "measured, none
    found". Callers that only test truthiness see no change (both are falsy).
    """
    import pandas as pd

    ucdp_id = _ISO2_TO_UCDP_ID.get(country_iso2)
    if ucdp_id is None:
        logger.debug("No UCDP ID for country %s", country_iso2)
        return None

    start_date = date.today() - timedelta(days=days)

    # Path 1: Bulk CSV (free, no auth needed)
    csv_df = _fetch_ucdp_csv()
    if not csv_df.empty and "country_id" in csv_df.columns:
        country_events = csv_df[csv_df["country_id"] == ucdp_id].copy()
        if not country_events.empty:
            # Filter by date
            country_events["_date"] = pd.to_datetime(country_events["date_start"], errors="coerce")
            country_events = country_events[country_events["_date"] >= pd.Timestamp(start_date)]
            if not country_events.empty:
                # Convert to the same dict format as the API
                events = []
                for _, row in country_events.iterrows():
                    events.append(
                        {
                            "date_start": str(row.get("date_start", ""))[:10],
                            "best": int(row.get("best", 0) or 0),
                            "best_est": int(row.get("best", 0) or 0),
                            "type_of_violence": int(row.get("type_of_violence", 0) or 0),
                            "country": row.get("country", ""),
                            "country_id": int(row.get("country_id", 0)),
                        }
                    )
                logger.info(
                    "UCDP CSV: %d events for %s (country_id=%d)",
                    len(events),
                    country_iso2,
                    ucdp_id,
                )
                return events

    # Path 2: API fallback (needs UCDP_API_KEY)
    headers: dict[str, str] = {"Accept": "application/json"}
    if api_key:
        headers["x-ucdp-access-token"] = api_key

    try:
        resp = requests.get(
            _UCDP_API_BASE,
            params={
                "Country": str(ucdp_id),
                "StartDate": start_date.isoformat(),
                "pagesize": 500,
            },
            headers=headers,
            timeout=15,
        )
        if resp.status_code == 401:
            logger.debug(
                "UCDP API requires auth (401). CSV fallback returned no data for %s. "
                "Using static conflict lists.",
                country_iso2,
            )
            return None
        resp.raise_for_status()
        data = resp.json()
        return data.get("Result", [])
    except Exception as exc:
        logger.debug("UCDP API failed for %s: %s", country_iso2, exc)
        return None


def _analyze_ucdp_events(events: list[dict]) -> dict[str, Any]:
    """Analyze UCDP events to compute conflict metrics.

    Returns dict with: events_30d, events_90d, fatalities_30d,
    fatalities_90d, conflict_type, trend.
    """
    if not events:
        return {
            "events_30d": 0,
            "events_90d": 0,
            "fatalities_30d": 0,
            "fatalities_90d": 0,
            "conflict_type": "none",
            "trend": "stable",
        }

    today = date.today()
    cutoff_30 = today - timedelta(days=30)
    cutoff_90 = today - timedelta(days=90)
    cutoff_prev_90 = today - timedelta(days=180)

    events_30d = 0
    events_90d = 0
    events_prev_90d = 0
    fatalities_30d = 0
    fatalities_90d = 0
    violence_types = set()

    for event in events:
        event_date_str = event.get("date_start", "")
        if not event_date_str:
            continue

        try:
            event_date = date.fromisoformat(event_date_str[:10])
        except (ValueError, TypeError):
            # INTENTIONAL: political event with an unparseable date cannot be placed on the conflict
            # timeline, so it is skipped.
            continue

        fatalities = int(event.get("best", event.get("best_est", 0)) or 0)
        violence_type = event.get("type_of_violence", 0)

        if event_date >= cutoff_30:
            events_30d += 1
            fatalities_30d += fatalities
        if event_date >= cutoff_90:
            events_90d += 1
            fatalities_90d += fatalities
            # Ledger R186: types are collected ONLY inside the 90-day window the
            # classification below keys on. Collecting them over the whole 365-day fetch
            # let an OLD state-based event label a currently quiet country: measured, a
            # single event 300 days ago gave events_90d=0 with conflict_type="civil_war"
            # while the intensity score from those same numbers was 0.0 -- so the report
            # printed "Civil War" beside an empty conflict. Types and counts must come
            # from the same window.
            violence_types.add(violence_type)
        elif event_date >= cutoff_prev_90:
            events_prev_90d += 1

    # Classify conflict type based on UCDP violence types IN THE LAST 90 DAYS:
    # 1 = state-based, 2 = non-state, 3 = one-sided
    if 1 in violence_types:
        conflict_type = "interstate_war" if events_90d > 50 else "civil_war"
    elif 2 in violence_types or 3 in violence_types:
        conflict_type = "low_intensity"
    else:
        conflict_type = "none" if events_90d == 0 else "low_intensity"

    # Trend: compare last 90 days vs previous 90 days
    if events_prev_90d > 0:
        ratio = events_90d / events_prev_90d
        if ratio > 1.5:
            trend = "escalating"
        elif ratio < 0.5:
            trend = "de-escalating"
        else:
            trend = "stable"
    else:
        trend = "escalating" if events_90d > 10 else "stable"

    return {
        "events_30d": events_30d,
        "events_90d": events_90d,
        "fatalities_30d": fatalities_30d,
        "fatalities_90d": fatalities_90d,
        "conflict_type": conflict_type,
        "trend": trend,
    }


# ---------------------------------------------------------------------------
# GDELT news-based conflict monitoring (free, no key)
# ---------------------------------------------------------------------------

_GDELT_BASE = "https://api.gdeltproject.org/api/v2/doc/doc"

# Rate limiting: GDELT has aggressive rate limits (~1 req/5s for free tier)
_gdelt_last_call: float = 0.0
_GDELT_MIN_INTERVAL: float = 5.0  # seconds between calls


def _fetch_gdelt_conflict_news(
    country_name: str,
    days: int = 7,
) -> dict[str, Any]:
    """Query GDELT for recent conflict/war news about a country.

    Includes rate limiting (5s between calls) to avoid GDELT's 429 responses.

    Returns dict with: mentions_count, avg_tone, available.

    ``available`` distinguishes "GDELT answered and found no coverage" from
    "GDELT was never successfully queried". A 200 response with an empty
    ``articles`` list is a real measurement of zero coverage (per GDELT's own
    ArtList semantics); a rate-limit, timeout or error is not. Without this the
    two collapse to ``mentions_count == 0`` and downstream reads a failed query
    as measured peace. Existing callers that only read ``mentions_count`` /
    ``avg_tone`` are unaffected.
    """
    global _gdelt_last_call

    if not country_name:
        return {"mentions_count": 0, "avg_tone": 0.0, "available": False}

    # Rate limiting
    import time

    now = time.time()
    elapsed = now - _gdelt_last_call
    if elapsed < _GDELT_MIN_INTERVAL:
        sleep_time = _GDELT_MIN_INTERVAL - elapsed
        logger.debug("GDELT rate limit: sleeping %.1fs", sleep_time)
        time.sleep(sleep_time)

    query = f'"{country_name}" (war OR conflict OR military OR bombing OR attack)'

    try:
        resp = requests.get(
            _GDELT_BASE,
            params={
                "query": query,
                "mode": "ArtList",
                "maxrecords": 50,
                "format": "json",
                "timespan": f"{days}days",
            },
            headers={"User-Agent": "Operator1/1.0"},
            timeout=15,
        )
        _gdelt_last_call = time.time()

        if resp.status_code == 429:
            logger.info("GDELT rate limited (429). Skipping news data.")
            return {"mentions_count": 0, "avg_tone": 0.0, "available": False}

        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        logger.debug("GDELT query failed for %s: %s", country_name, exc)
        return {"mentions_count": 0, "avg_tone": 0.0, "available": False}

    articles = data.get("articles", [])
    if not articles:
        # A 200 with no articles is a successful measurement of zero coverage.
        return {"mentions_count": 0, "avg_tone": 0.0, "available": True}

    # GDELT ArtList mode provides tone as a float in each article.
    # Negative = negative sentiment, positive = positive sentiment.
    # If tone is missing, estimate from title keywords.
    tones = []
    negative_keywords = {
        "war",
        "attack",
        "kill",
        "bomb",
        "death",
        "destroy",
        "invasion",
        "missile",
        "casualt",
        "strike",
        "combat",
    }
    for article in articles:
        tone = article.get("tone")
        if tone is not None and isinstance(tone, (int, float)):
            tones.append(float(tone))
        else:
            # Estimate tone from title keywords
            title = (article.get("title") or "").lower()
            neg_count = sum(1 for kw in negative_keywords if kw in title)
            if neg_count > 0:
                tones.append(-2.0 * neg_count)
            else:
                tones.append(0.0)

    avg_tone = sum(tones) / len(tones) if tones else 0.0

    return {
        "mentions_count": len(articles),
        "avg_tone": avg_tone,
        "available": True,
    }


# ---------------------------------------------------------------------------
# Conflict intensity scoring
# ---------------------------------------------------------------------------


def _fatality_intensity(fatalities_30d: int, saturate_at: float) -> float:
    """Saturating hyperbola for 30-day fatalities: ``x / (x + k)``.

    A positive slope at every point, so distinct death counts never collapse to
    the same value; bounded in [0, 1) with no clamp. ``saturate_at`` is the
    half-intensity point -- at ``x = k`` the term is exactly 0.5.

    Extracted from ``_compute_intensity_score`` so the curve can be exercised at
    full precision: the score returned by that function is rounded to three
    decimals, which is coarser than the tail of this curve.
    """
    if fatalities_30d <= 0 or saturate_at <= 0:
        return 0.0
    return fatalities_30d / (fatalities_30d + saturate_at)


def _power_mean(values: list[float], weights: list[float], p: float) -> float:
    """Weighted power mean of ``values``, with the weights normalised to sum 1.

    ``(sum(w_i * x_i**p)) ** (1/p)``. Interpretations that matter here:

    - ``p = 1`` is the arithmetic mean (the previous behaviour).
    - ``p -> 0`` is the geometric mean, which is what indices of this kind
      (INFORM and similar) use.
    - Any ``p < 1`` is **non-compensatory**: a single low component is not fully
      offset by high components, which is the property a "conflict intensity"
      number should have -- one severe dimension should register.

    The geometric mean in its literal product form was rejected: a single zero
    component collapses the whole result to zero, so a sanctioned-but-otherwise-
    peaceful country would score 0.0 and be indistinguishable from a peaceful
    one. The power mean avoids that, because a zero contributes ``w * 0**p = 0``
    to the sum while still dragging the mean down.

    ``p`` must be positive. Values at or below zero, and non-finite inputs, fall
    back to the arithmetic mean rather than raising, since this runs inside a
    scoring path that must always return a number.
    """
    if not values:
        return 0.0
    total_w = sum(weights)
    if total_w <= 0:
        return 0.0
    if p <= 0 or not math.isfinite(p):
        return sum(w * x for w, x in zip(weights, values, strict=False)) / total_w
    # R493: a NEGATIVE value with a fractional p yields a COMPLEX number rather
    # than raising, so the except below never fired: `_power_mean([-1.0, 1.0],
    # [1, 1], 0.5)` returned `0.5j`, and `_compute_intensity_score` then died on
    # `min(max(0.5j, 0.0), 1.0)` with "TypeError: '>' not supported between
    # instances of 'float' and 'complex'" -- inside a scoring path whose own
    # docstring says it "must always return a number".  `events_30d / 20.0` is
    # one such negative producer (measured: `_compute_intensity_score(-5, ...)`
    # raised).  Guard the domain explicitly: any non-finite or negative value
    # falls back to the arithmetic mean.
    if not all(math.isfinite(v) and v >= 0.0 for v in values):
        return sum(w * x for w, x in zip(weights, values, strict=False)) / total_w
    try:
        acc = sum(w * (x**p) for w, x in zip(weights, values, strict=False))
        result = (acc / total_w) ** (1.0 / p)
        if isinstance(result, complex) or not math.isfinite(result):
            raise ValueError("non-real power mean")
        return result
    except (OverflowError, ValueError, ZeroDivisionError):
        # Degenerate input (e.g. an extreme p): fall back rather than propagate.
        return sum(w * x for w, x in zip(weights, values, strict=False)) / total_w


def _compute_intensity_score(
    events_30d: int,
    events_90d: int,
    fatalities_30d: int,
    is_active_war: bool,
    is_sanctioned: bool,
    is_fragile: bool,
    news_mentions: int,
    news_tone: float = 0.0,
    ucdp_data_available: bool = True,
    gdelt_data_available: bool = True,
) -> float:
    """Compute a 0-1 conflict intensity score from multiple signals.

    Weighting (each dimension's share of a power mean):
      - UCDP events (40%): based on event count relative to thresholds
      - Fatalities (20%): saturating hyperbola on the 30-day death count
      - Static flags (25%): active war (0.6), sanctions (0.2), fragile (0.2)
      - News intensity (15%): GDELT mention count, modulated by tone

    ``news_tone`` defaults to 0.0, which reproduces the previous score exactly --
    the parameter is additive so every existing caller is unaffected.

    Availability (the INFORM principle)
    ------------------------------------
    ``ucdp_data_available`` / ``gdelt_data_available`` distinguish "this
    dimension measured quiet" from "this dimension was never measured". The
    score is defined on a 0-1 scale where 0 means *peace*, and a zero that
    stands in for a failed API call silently asserts peace that was never
    observed. INFORM does not do this: a missing indicator is *excluded* from
    its dimension and the remaining weights are renormalised, never counted as
    0. The same is done here -- an unavailable dimension is dropped and the
    four weights are renormalised over what remains, so an active war assessed
    from static lists alone still scores ~1.0 instead of being diluted by three
    fabricated zeros.

    When every dimension is available (the default) the result is unchanged.
    ``0`` is a real measurement when ``True`` and an absence when ``False``.

    Returns float in [0.0, 1.0].
    """
    # Event intensity: 0 events = 0, 10+ events/30d = 0.5, 50+ = 0.8, 200+ = 1.0
    #
    # The middle ramp's denominator is 40, not 80. The ramp has to span the 40 events
    # between the two documented anchors (0.5 at 10, 0.8 at 50 -> slope 0.0075), and the
    # old 1/80 gave slope 0.0125: measured, 49 events scored **0.9875** and then 50 events
    # dropped to **0.8000**, so the published intensity FELL from 0.219 to 0.177 as the
    # event count rose. Both the docstring and the sentence above name the anchors, so the
    # curve is pinned to them now.
    if events_30d == 0:
        event_score = 0.0
    elif events_30d < 10:
        event_score = events_30d / 20.0
    elif events_30d < 50:
        event_score = 0.5 + (events_30d - 10) * 0.3 / 40.0
    else:
        event_score = min(0.8 + (events_30d - 50) / 750.0, 1.0)

    # Fatality intensity: saturating hyperbola, x / (x + k).
    #
    # This replaces `min(log10(x+1)/4, 1.0)`, which reaches exactly 1.0 at 10,000
    # fatalities -- so 50,000 and 500,000 scored identically, and the most extreme
    # humanitarian catastrophes were indistinguishable from each other. The
    # log4 curve also rose steeply at the low end (a mere 10 deaths scored 0.26).
    #
    # The hyperbola keeps a positive slope everywhere, so a fixture with 10k and
    # one with 100k fatalities now differ, while remaining bounded in [0, 1)
    # without a clamp. `k` is the half-intensity point: at x = k the term is 0.5.
    # k = 500 puts that point near a mid-scale conflict, and rises to ~0.99 only
    # at ~50,000 deaths, leaving headroom for the worst cases.
    #
    # Configurable so the knee can be moved without a code change.
    _fatality_saturate_at = float(get_weight("conflict_weights.fatality_saturate_at", 500.0))
    fatality_score = _fatality_intensity(fatalities_30d, _fatality_saturate_at)

    # Static flags
    flag_score = 0.0
    if is_active_war:
        flag_score += 0.6
    if is_sanctioned:
        flag_score += 0.2
    if is_fragile:
        flag_score += 0.2
    flag_score = min(flag_score, 1.0)

    # News intensity, now modulated by the tone we fetch but previously discarded.
    #
    # `assess_conflict_risk` has always read GDELT's `avg_tone` and stored it on
    # the result (`result.news_conflict_tone`), but it was never passed here, so
    # only the *volume* of coverage counted and its *polarity* was thrown away.
    # Ten neutral articles and ten "massacre" articles scored identically despite
    # the API call having been paid for.
    #
    # The tone is folded into this term rather than added as a fifth weighted
    # component, so the published `conflict_weights.*` keep their meaning and no
    # reweighting is implied. `news_tone` defaults to 0.0, which reproduces the
    # old score exactly -- the change is additive for every existing caller.
    if news_mentions == 0:
        news_score = 0.0
    elif news_mentions < 10:
        news_score = news_mentions / 20.0
    else:
        news_score = min(0.5 + (news_mentions - 10) / 80.0, 1.0)

    # GDELT tone is negative-for-negative: a strongly negative average tone means
    # hostile coverage. Map it to a bounded multiplier in [1 - t, 1 + t] so a
    # negative tone raises intensity and a positive tone lowers it, without the
    # tone ever dominating the mention count that carries the bulk of the signal.
    # Tone is documented on roughly [-10, +10]; dividing by 10 normalises it.
    _tone_weight = float(get_weight("conflict_weights.tone_influence", 0.35))
    _tone_norm = max(-1.0, min(1.0, -float(news_tone) / 10.0))
    _tone_multiplier = 1.0 + _tone_weight * _tone_norm
    news_score = min(1.0, max(0.0, news_score * _tone_multiplier))

    # Weighted combination (configurable via scoring_weights.yml conflict_weights).
    #
    # Combined with a power mean rather than the arithmetic mean, so the score is
    # not fully compensatory: one severe dimension registers instead of being
    # diluted by three quiet ones. `p = 1` restores the arithmetic mean exactly,
    # so the previous behaviour is one config value away; `p -> 0` approaches the
    # geometric mean used by comparable indices. See `_power_mean`.
    #
    # Dimensions whose data source did not answer are EXCLUDED and the weights
    # renormalised over the rest (the INFORM treatment of missing data). Without
    # this, a skipped or failed UCDP/GDELT call contributes a zero that reads as
    # measured peace and drags an active war down to ~0.62. `_power_mean`
    # normalises by the weight total, so dropping the weights is all that is
    # needed. At least one dimension always remains: the static flags need no API.
    # R121: these four defaults were also hardcoded here as inline literals while
    # `scoring_weights.get_conflict_weights()` held the same four -- two copies of one table,
    # which is the drift class that produced R103/R105/R110. The accessor is now the single
    # source and was dead until this wiring. Verified equal to the literals it replaces
    # (0.40 / 0.20 / 0.25 / 0.15) on the live config. `power`, `fatality_saturate_at` and
    # `tone_influence` live in the same block and are read where they are used.
    from operator1.scoring_weights import get_conflict_weights

    _cw = get_conflict_weights()
    _w_event = float(_cw["event_score"])
    _w_fatality = float(_cw["fatality_score"])
    _w_flag = float(_cw["flag_score"])
    _w_news = float(_cw["news_score"])
    _aggregate_power = float(get_weight("conflict_weights.power", 0.5))

    components = [flag_score]
    weights = [_w_flag]
    if ucdp_data_available:
        components = [event_score, fatality_score, *components]
        weights = [_w_event, _w_fatality, *weights]
    if gdelt_data_available:
        components.append(news_score)
        weights.append(_w_news)

    intensity = _power_mean(components, weights, _aggregate_power)

    return round(min(max(intensity, 0.0), 1.0), 3)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def assess_conflict_risk(
    country_iso2: str,
    company_name: str | None = None,
    skip_ucdp: bool = False,
    skip_gdelt: bool = False,
    ucdp_api_key: str = "",
) -> ConflictRiskResult:
    """Assess war/conflict risk for a country and optionally a company.

    Parameters
    ----------
    country_iso2:
        ISO-2 country code (e.g. 'UA', 'US', 'IL').
    company_name:
        Optional company name for company-level conflict assessment.
    skip_ucdp:
        If True, skip the UCDP API call (use static lists only).
    skip_gdelt:
        If True, skip the GDELT API call.

    Returns
    -------
    ConflictRiskResult with all conflict risk fields populated.
    """
    result = ConflictRiskResult(
        country_iso2=country_iso2,
        assessment_date=date.today().isoformat(),
    )

    cc = country_iso2.upper()

    # ------------------------------------------------------------------
    # 1. Static list checks (always available, no API calls)
    # ------------------------------------------------------------------
    result.fragile_state_flag = cc in FRAGILE_CONFLICT_STATES
    result.sanctions_flag = cc in SANCTIONED_COUNTRIES
    is_active_war = cc in ACTIVE_WAR_COUNTRIES
    result.data_sources_used.append("static_lists")

    if result.fragile_state_flag:
        logger.info("Country %s is on World Bank FCS list", cc)
    if result.sanctions_flag:
        logger.info("Country %s is under major international sanctions", cc)
    if is_active_war:
        logger.info("Country %s has active armed conflict", cc)

    # ------------------------------------------------------------------
    # 2. UCDP event data (free, no key)
    # ------------------------------------------------------------------
    events_30d = 0
    events_90d = 0
    fatalities_30d = 0
    fatalities_90d = 0
    ucdp_conflict_type = "none"
    ucdp_trend = "stable"
    # False until a real fetch returns data. Distinguishes "UCDP said zero" from
    # "UCDP was skipped or failed", which `events_30d == 0` cannot.
    ucdp_answered = False

    # Auto-detect UCDP key from environment if not provided
    if not ucdp_api_key:
        import os

        ucdp_api_key = os.environ.get("UCDP_API_KEY", "")

    if not skip_ucdp:
        ucdp_events = _fetch_ucdp_events(cc, days=365, api_key=ucdp_api_key)
        # `None` means UCDP never answered; a list (even empty) means it did.
        # Zero events from a successful fetch is measured peace, and must not be
        # confused with the absence of a measurement.
        if ucdp_events is not None:
            ucdp_answered = True
        if ucdp_events:
            analysis = _analyze_ucdp_events(ucdp_events)
            events_30d = analysis["events_30d"]
            events_90d = analysis["events_90d"]
            fatalities_30d = analysis["fatalities_30d"]
            fatalities_90d = analysis["fatalities_90d"]
            ucdp_conflict_type = analysis["conflict_type"]
            ucdp_trend = analysis["trend"]
            result.data_sources_used.append("ucdp_ged")

    result.recent_events_30d = events_30d
    result.recent_events_90d = events_90d
    result.recent_fatalities_30d = fatalities_30d
    result.recent_fatalities_90d = fatalities_90d
    result.conflict_trend = ucdp_trend

    # ------------------------------------------------------------------
    # 3. GDELT news monitoring (free, no key)
    # ------------------------------------------------------------------
    news_mentions = 0
    news_tone = 0.0
    # False until a real fetch returns articles. Distinguishes "GDELT found no
    # coverage" from "GDELT was skipped or failed".
    gdelt_answered = False

    if not skip_gdelt:
        country_name = _ISO2_TO_NAME.get(cc, "")
        if country_name:
            gdelt = _fetch_gdelt_conflict_news(country_name, days=7)
            news_mentions = gdelt["mentions_count"]
            news_tone = gdelt["avg_tone"]
            # `available` is set by the fetcher: False on rate-limit, timeout or
            # error; True when GDELT actually answered -- including the valid
            # "no coverage found" case, which is a real measurement of zero.
            # Default True keeps mocks and older callers that omit the key working.
            gdelt_answered = bool(gdelt.get("available", True))
            if gdelt_answered:
                # Only record GDELT as a contributing source when it answered.
                # Previously this was appended unconditionally, so a rate-limited
                # call still raised the confidence score below.
                result.data_sources_used.append("gdelt")

    result.news_conflict_mentions_7d = news_mentions
    result.news_conflict_tone = news_tone
    result.ucdp_data_available = ucdp_answered
    result.gdelt_data_available = gdelt_answered

    # ------------------------------------------------------------------
    # 4. Compute conflict intensity score
    # ------------------------------------------------------------------
    result.conflict_intensity_score = _compute_intensity_score(
        events_30d=events_30d,
        events_90d=events_90d,
        fatalities_30d=fatalities_30d,
        is_active_war=is_active_war,
        is_sanctioned=result.sanctions_flag,
        is_fragile=result.fragile_state_flag,
        news_mentions=news_mentions,
        # Now actually consumed. This was read from GDELT and stored on the
        # result but never passed here, so coverage polarity was discarded and
        # only its volume counted.
        news_tone=news_tone,
        # Distinguish "measured quiet" from "never measured". A skipped or failed
        # UCDP/GDELT call otherwise contributes a zero that asserts peace, which
        # is the conflation INFORM avoids by excluding and renormalising.
        ucdp_data_available=ucdp_answered,
        gdelt_data_available=gdelt_answered,
    )

    # ------------------------------------------------------------------
    # 5. Set flags and classify
    # ------------------------------------------------------------------
    # Country conflict flag: intensity > 0.3 OR active war OR sanctions OR recent events
    result.country_conflict_flag = (
        result.conflict_intensity_score > 0.3
        or is_active_war
        or result.sanctions_flag
        or events_30d > 5
    )

    # Conflict type: use UCDP classification if available, else infer
    if ucdp_conflict_type != "none":
        result.conflict_type = ucdp_conflict_type
    elif is_active_war:
        result.conflict_type = "interstate_war"
    elif result.sanctions_flag:
        result.conflict_type = "sanctions"
    elif result.fragile_state_flag and events_90d > 0:
        result.conflict_type = "low_intensity"
    else:
        result.conflict_type = "none"

    # Company conflict flag: if the company is in a conflict-affected country
    # Future enhancement: check if company operations/revenue are in conflict zones
    if company_name and result.country_conflict_flag:
        result.company_conflict_flag = True

    # ------------------------------------------------------------------
    # 6. Confidence score
    # ------------------------------------------------------------------
    # Based on how many data sources contributed
    source_count = len(result.data_sources_used)
    if source_count >= 3:
        result.confidence = 0.9
    elif source_count >= 2:
        result.confidence = 0.7
    else:
        result.confidence = 0.5

    logger.info(
        "Conflict risk for %s: intensity=%.2f, type=%s, flag=%s, sources=%s",
        cc,
        result.conflict_intensity_score,
        result.conflict_type,
        result.country_conflict_flag,
        result.data_sources_used,
    )

    return result


# ---------------------------------------------------------------------------
# Cache injection helper
# ---------------------------------------------------------------------------


def assess_linked_entity_conflict(
    linked_entities: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Assess conflict risk propagation from linked entities.

    For each linked entity group (suppliers, customers, competitors, etc.),
    checks whether entities operate in conflict zones and computes the
    impact on the target company.

    Logic:
      - Supplier in conflict zone -> RISK: supply chain disruption
      - Customer in conflict zone -> RISK: revenue loss
      - Competitor in conflict zone -> BENEFIT: competitive advantage
      - Financial institution in conflict zone -> RISK: credit/funding risk

    Parameters
    ----------
    linked_entities:
        Dict from entity discovery: {group_name: [entity_dict, ...]}.
        Each entity dict should have at minimum 'country' (ISO-2).
    (No target_conflict argument: the target's OWN conflict reaches the cache through
    `inject_conflict_risk_into_cache(cache, conflict_result)` at main.py:1493, which runs
    BEFORE this function. The parameter existed, was passed by the caller, and was never
    read in this 149-line body -- removed 2026-12-18 (ledger R109) so the signature stops
    claiming an input that does nothing.)

    Returns
    -------
    Dict with linked entity conflict analysis:
      - supply_chain_risk_score (0-1)
      - revenue_exposure_score (0-1)
      - competitive_advantage_score (0-1)
      - linked_entities_in_conflict (list of affected entities)
      - linked_conflict_summary (human-readable text)
    """
    if not linked_entities:
        return {
            "supply_chain_risk_score": 0.0,
            "revenue_exposure_score": 0.0,
            "competitive_advantage_score": 0.0,
            "linked_entities_in_conflict": [],
            "linked_conflict_summary": "No linked entities available for conflict analysis.",
        }

    # Risk weights by relationship group
    _GROUP_RISK_TYPE = {
        "suppliers": "supply_chain",
        "customers": "revenue",
        "competitors": "competitive_advantage",
        "financial_institutions": "credit",
        "logistics": "supply_chain",
        "regulators": "regulatory",
    }

    supply_chain_risks = []
    revenue_risks = []
    competitive_advantages = []
    affected_entities = []

    for group_name, entities in linked_entities.items():
        risk_type = _GROUP_RISK_TYPE.get(group_name, "other")

        for entity in entities:
            entity_country = (entity.get("country") or "").upper()
            entity_name = entity.get("name", entity.get("ticker", "unknown"))

            if not entity_country:
                continue

            # Quick conflict check using static lists (no API calls)
            is_war = entity_country in ACTIVE_WAR_COUNTRIES
            is_sanctioned = entity_country in SANCTIONED_COUNTRIES
            is_fragile = entity_country in FRAGILE_CONFLICT_STATES
            is_affected = is_war or is_sanctioned or is_fragile

            if not is_affected:
                continue

            # Determine severity
            if is_war:
                severity = 1.0
                reason = "active armed conflict"
            elif is_sanctioned:
                severity = 0.7
                reason = "international sanctions"
            else:
                severity = 0.3
                reason = "fragile state"

            affected_entities.append(
                {
                    "name": entity_name,
                    "country": entity_country,
                    "group": group_name,
                    "risk_type": risk_type,
                    "severity": severity,
                    "reason": reason,
                }
            )

            if risk_type == "supply_chain":
                supply_chain_risks.append(severity)
            elif risk_type == "revenue":
                revenue_risks.append(severity)
            elif risk_type == "competitive_advantage":
                competitive_advantages.append(severity)
            elif risk_type == "credit":
                supply_chain_risks.append(severity * 0.5)  # credit risk is indirect

    # Compute aggregate scores (max severity across affected entities)
    supply_chain_score = max(supply_chain_risks) if supply_chain_risks else 0.0
    revenue_score = max(revenue_risks) if revenue_risks else 0.0
    competitive_score = max(competitive_advantages) if competitive_advantages else 0.0

    # Build summary
    summary_parts = []
    if supply_chain_risks:
        count = len(supply_chain_risks)
        summary_parts.append(
            f"{count} supplier/logistics {'partner' if count == 1 else 'partners'} "
            f"in conflict zones (supply chain risk: {supply_chain_score:.0%})"
        )
    if revenue_risks:
        count = len(revenue_risks)
        summary_parts.append(
            f"{count} {'customer' if count == 1 else 'customers'} "
            f"in conflict zones (revenue exposure: {revenue_score:.0%})"
        )
    if competitive_advantages:
        count = len(competitive_advantages)
        summary_parts.append(
            f"{count} {'competitor' if count == 1 else 'competitors'} "
            f"in conflict zones (potential competitive advantage)"
        )

    summary = "; ".join(summary_parts) if summary_parts else "No linked entities in conflict zones."

    logger.info(
        "Linked entity conflict: %d affected (%d supply chain, %d revenue, %d competitors)",
        len(affected_entities),
        len(supply_chain_risks),
        len(revenue_risks),
        len(competitive_advantages),
    )

    return {
        "supply_chain_risk_score": round(supply_chain_score, 3),
        "revenue_exposure_score": round(revenue_score, 3),
        "competitive_advantage_score": round(competitive_score, 3),
        "linked_entities_in_conflict": affected_entities,
        "linked_conflict_summary": summary,
    }


# ---------------------------------------------------------------------------
# Cache injection helper
# ---------------------------------------------------------------------------


def inject_conflict_risk_into_cache(
    cache: pd.DataFrame,
    conflict_result: ConflictRiskResult,
    linked_conflict: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Add conflict risk columns to the daily cache DataFrame.

    Parameters
    ----------
    cache:
        Daily cache DataFrame (with DatetimeIndex).
    conflict_result:
        Result from ``assess_conflict_risk()``.

    Returns
    -------
    cache with added columns: country_conflict_flag, company_conflict_flag,
    conflict_intensity_score, sanctions_flag.
    """
    cache["country_conflict_flag"] = int(conflict_result.country_conflict_flag)
    cache["company_conflict_flag"] = int(conflict_result.company_conflict_flag)
    cache["conflict_intensity_score"] = conflict_result.conflict_intensity_score
    cache["sanctions_flag"] = int(conflict_result.sanctions_flag)
    cache["fragile_state_flag"] = int(conflict_result.fragile_state_flag)
    cache["conflict_type"] = conflict_result.conflict_type

    # Linked entity conflict propagation columns
    if linked_conflict is not None:
        cache["supply_chain_risk_score"] = linked_conflict.get("supply_chain_risk_score", 0.0)
        cache["revenue_exposure_score"] = linked_conflict.get("revenue_exposure_score", 0.0)
        cache["competitive_advantage_score"] = linked_conflict.get(
            "competitive_advantage_score", 0.0
        )

    # Apply time-varying conflict flags for historical accuracy
    cache = _apply_time_varying_conflict(cache, conflict_result)

    return cache


def _apply_time_varying_conflict(
    cache: pd.DataFrame,
    conflict_result: ConflictRiskResult,
) -> pd.DataFrame:
    """Set conflict flags to 0 before the conflict start date.

    For countries with known conflict start dates, the daily cache
    should show flag=0 (peaceful) before the war started, not the
    current conflict status for the entire 2-year window.

    This gives temporal models accurate historical context:
    a company in Ukraine was NOT in survival mode before Feb 2022.
    """
    import pandas as pd

    cc = conflict_result.country_iso2.upper()
    start_str = CONFLICT_START_DATES.get(cc)

    if not start_str or not conflict_result.country_conflict_flag:
        return cache

    try:
        start_ts = pd.Timestamp(start_str)
    except Exception:
        return cache

    # R499: the previous guard was `if not hasattr(cache.index, "dtype")` --
    # every pandas Index has a `dtype`, so it checked nothing. Measured on
    # pandas 2.3: a tz-aware index raised "Invalid comparison between
    # dtype=datetime64[ns, UTC] and Timestamp", a RangeIndex and a string index
    # raised "'<' not supported between instances of 'numpy.ndarray' and
    # 'Timestamp'". The call is wrapped in a bare `except Exception` in
    # main.py, so the whole conflict-assessment injection logged a warning for
    # the run. Require a real DatetimeIndex and drop a tz onto the naive clock
    # before comparing with the naive `start_ts`.
    if not isinstance(cache.index, pd.DatetimeIndex) or cache.index.empty:
        return cache
    if cache.index.tz is not None:
        cache = cache.copy()
        cache.index = cache.index.tz_localize(None)

    pre_conflict = cache.index < start_ts

    if not pre_conflict.any():
        return cache  # all dates are after the conflict start

    # Zero out conflict flags for pre-conflict period
    conflict_cols = [
        "country_conflict_flag",
        "company_conflict_flag",
        "conflict_intensity_score",
    ]
    for col in conflict_cols:
        if col in cache.columns:
            cache.loc[pre_conflict, col] = 0

    # Keep sanctions and fragile state flags unchanged (they may predate the war)

    n_pre = pre_conflict.sum()
    n_post = (~pre_conflict).sum()
    logger.info(
        "Time-varying conflict for %s: %d days peaceful (before %s), %d days conflict",
        cc,
        n_pre,
        start_str,
        n_post,
    )

    return cache


# ---------------------------------------------------------------------------
# Supply chain stress flag (unified signal)
# ---------------------------------------------------------------------------


def compute_supply_chain_stress(
    conflict_result=None,
    linked_caches: dict | None = None,
    relationships: dict | None = None,
) -> dict:
    """Compute a unified supply chain stress flag.

    Combines geopolitical supply chain risk (from conflict assessment),
    supplier financial health (from linked entity caches), and supplier
    diversity into a single actionable signal.

    App core idea Section F.1 Category 6: ``supply_chain_stress_flag``.

    Returns dict with ``available``, ``supply_chain_stress_flag``,
    ``supply_chain_stress_score``, ``stressed_suppliers``, ``stress_sources``.
    """
    result = {
        "available": False,
        "supply_chain_stress_flag": False,
        "supply_chain_stress_score": 0.0,
        "stressed_suppliers": [],
        "stress_sources": [],
        "n_suppliers_tracked": 0,
    }

    scores = []

    # Component 1: Geopolitical supply chain risk
    #
    # Ledger R184: this used to start with `if hasattr(conflict_result,
    # "supply_chain_risk_score")` and read that attribute. `ConflictRiskResult` has NO
    # such field (verified: `dataclasses.fields()` lists 20, none of them this) and the
    # call site passes the object `assess_conflict_risk` returns, so the branch was
    # ALWAYS false -- a decoy that read like a data path. `supply_chain_risk_score` is a
    # key of the LINKED result dict (`assess_linked_entity_conflict`), not of this
    # dataclass, and the linked path reaches this score through `linked_caches` below.
    # The intensity fallback is therefore the only geo term, and it is what has always
    # run: measured, a ConflictRiskResult with intensity 0.9 gives geo_score 0.45.
    geo_score = 0.0
    if conflict_result is not None:
        if conflict_result.conflict_intensity_score > 0.5:
            geo_score = conflict_result.conflict_intensity_score * 0.5
        if geo_score > 0.3:
            result["stress_sources"].append(f"geopolitical_risk ({geo_score:.2f})")
        scores.append(geo_score)

    # Component 2: Supplier financial health
    supplier_health_score = 0.0
    if linked_caches and relationships:
        supplier_ids = []
        for group_name in ("suppliers", "logistics"):
            group = relationships.get(group_name, [])
            if isinstance(group, list):
                for ent in group:
                    eid = ""
                    if isinstance(ent, dict):
                        eid = ent.get("isin", "") or ent.get("ticker", "")
                    elif hasattr(ent, "isin"):
                        eid = getattr(ent, "isin", "") or getattr(ent, "ticker", "")
                    if eid:
                        supplier_ids.append(eid)

        result["n_suppliers_tracked"] = len(supplier_ids)
        stressed = []
        for sid in supplier_ids:
            scache = linked_caches.get(sid)
            if scache is None or getattr(scache, "empty", True):
                continue
            if "fh_composite_score" in scache.columns:
                fh = scache["fh_composite_score"].dropna()
                if len(fh) > 0 and float(fh.iloc[-1]) < 30:
                    stressed.append(sid)
            elif "company_survival_mode_flag" in scache.columns:
                sf = scache["company_survival_mode_flag"].dropna()
                if len(sf) > 0 and int(sf.iloc[-1]) == 1:
                    stressed.append(sid)

        if stressed:
            result["stressed_suppliers"] = stressed
            supplier_health_score = min(1.0, len(stressed) / max(len(supplier_ids), 1))
            result["stress_sources"].append(
                f"supplier_distress ({len(stressed)}/{len(supplier_ids)})"
            )
        scores.append(supplier_health_score)

    if not scores:
        return result

    combined = (0.5 * geo_score + 0.5 * supplier_health_score) if len(scores) > 1 else scores[0]
    result["supply_chain_stress_score"] = round(combined, 3)
    result["supply_chain_stress_flag"] = combined > 0.4
    result["available"] = True
    return result


# ---------------------------------------------------------------------------
# Product-weighted conflict exposure
# ---------------------------------------------------------------------------


def compute_product_weighted_conflict_exposure(
    conflict_result: ConflictRiskResult,
    segment_shares: dict[str, float],
    segment_geo_exposure: dict[str, float] | None = None,
) -> float:
    """Compute product-weighted conflict exposure.

    When segment geographic exposure data is available, weights the
    conflict intensity by each product's manufacturing/supply chain
    dependency on the affected region.

    Parameters
    ----------
    conflict_result:
        Result from ``assess_conflict_risk()``.
    segment_shares:
        Dict of {segment_name: revenue_share} (values sum to ~1.0).
    segment_geo_exposure:
        Optional dict of {segment_name: exposure_to_conflict_zone}.
        Values 0-1 where 1.0 = fully dependent on conflict zone.
        If None, defaults to uniform exposure (all segments equal).

    Returns
    -------
    Product-weighted conflict intensity (0-1).
    """
    if not conflict_result or conflict_result.conflict_intensity_score <= 0:
        return 0.0

    base_intensity = conflict_result.conflict_intensity_score

    if segment_geo_exposure:
        # Weighted by actual geographic exposure per segment
        weighted = sum(
            segment_shares.get(name, 0) * segment_geo_exposure.get(name, 0.5)
            for name in segment_shares
        )
        # Clamped to the documented 0-1 range (ledger R185). `weighted` is a sum of
        # share x exposure, so it stays in [0, 1] only while the shares sum to 1 and each
        # exposure is in [0, 1] -- neither is validated. Measured before the clamp:
        # shares summing to 2 with exposure 1.0 returned **1.8**, and an exposure of 1.5
        # returned **1.35**, both above the docstring's "Product-weighted conflict
        # intensity (0-1)". Every well-formed input is unchanged (0.54 and 0.9 measured
        # the same before and after), and the module already clamps the same way at
        # `_compute_intensity_score` (``round(min(max(intensity, 0.0), 1.0), 3)``).
        return min(max(base_intensity * weighted, 0.0), 1.0)

    # Default: uniform exposure (same as before product analysis)
    return base_intensity
