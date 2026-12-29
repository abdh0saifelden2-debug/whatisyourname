"""Shared HTTP utilities with disk caching, retries, and request logging.

Ledger R160 -- what is TRUE about the two claims this docstring used to make:

* "**Every** API client in the pipeline routes requests through this module" is
  false. Measured 2026-12-20: **6 of 59** files in `operator1/clients/` import
  `operator1.http_utils`, while **26** call `requests.get/post/Session` directly
  (4 do both). A client that does not route through here gets no retry policy, no
  disk cache and no log entry.
* "audit logging" is not delivered. The log is an in-memory list that is appended
  to at four sites and then **never persisted**: `flush_request_log`,
  `get_request_log` and `clear_request_log` have **0 production callers** (the only
  callers are two tests). Nothing reads `cache/request_log.jsonl` because nothing
  writes it.

The logging API is kept as-is: it is a working capability with no consumer, and
wiring it into the post-run artifacts changes what a run writes (rules 6-8).
What is corrected here is the claim, so the next reader is not told the log exists.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import requests

from operator1.config_loader import get_global_config
from operator1.constants import CACHE_DIR
from operator1.errors import ClientError

logger = logging.getLogger(__name__)

# Module-level request log (populated during pipeline run).
_request_log: list[dict[str, Any]] = []


class HTTPError(ClientError):
    """Raised when an HTTP request fails after all retries."""

    def __init__(self, url: str, status_code: int, detail: str = "") -> None:
        self.url = url
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"HTTP {status_code} for {url}: {detail}")


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------


def _cache_key(url: str, params: dict[str, Any] | None) -> str:
    """Deterministic hash for a request (URL + sorted params)."""
    raw = url + json.dumps(params or {}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def _cache_path(cache_dir: str, key: str) -> Path:
    return Path(cache_dir) / f"{key}.json"


def _read_cache(cache_dir: str, key: str, ttl_hours: float) -> dict | list | None:
    """Return cached response if it exists and is fresh, else None."""
    path = _cache_path(cache_dir, key)
    if not path.exists():
        return None

    age_hours = (time.time() - path.stat().st_mtime) / 3600
    if age_hours > ttl_hours:
        logger.debug("Cache expired (%.1fh > %.1fh): %s", age_hours, ttl_hours, path)
        return None

    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        logger.warning("Corrupt cache file, ignoring: %s", path)
        return None


def _write_cache(cache_dir: str, key: str, data: Any) -> None:
    """Persist JSON-serialisable response to disk."""
    os.makedirs(cache_dir, exist_ok=True)
    path = _cache_path(cache_dir, key)
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
    except (TypeError, OSError) as exc:
        logger.warning("Failed to write cache %s: %s", path, exc)


# ---------------------------------------------------------------------------
# API key injection
# ---------------------------------------------------------------------------


def inject_api_key(url: str, api_key: str) -> str:
    """Append ``apikey=<key>`` to *url* as a QUERY parameter.

    R249: the key must be inserted into the query, before any ``#fragment``, and an
    existing ``apikey`` must be replaced rather than duplicated:

    * with a fragment, the old body appended INSIDE it (``.../data#section?apikey=K``)
      and every HTTP client strips the fragment before sending -- the request carried
      no key and the API answered 401 while the URL looked right in a log;
    * a duplicated ``apikey`` is resolved first-seen-wins by most parsers, so the OLD
      key would win over the new one.

    No production caller today (measured: the only reference is a smoke test), but the
    rule is stated by the clause in `tests/test_contracts_http_utils.py` so the function
    is not left wrong for the first caller.
    """
    base, hash_sep, fragment = url.partition("#")
    head, _query_sep, query = base.partition("?")
    parts = [p for p in query.split("&") if p and not p.startswith("apikey=")]
    parts.append(f"apikey={api_key}")
    # The `?` is emitted whenever there is a query to attach -- `query_sep` is empty on
    # the no-query branch, which dropped it and produced `.../dapikey=KEY` (measured).
    return f"{head}?{'&'.join(parts)}{hash_sep}{fragment}"


# ---------------------------------------------------------------------------
# Per-host rate limiter (token-bucket style per spec D.4)
# ---------------------------------------------------------------------------

_last_request_time_by_host: dict[str, float] = {}

# Per-host rate limits (calls per second). APIs with known limits get
# specific values; others fall back to the global config default.
_HOST_RATE_LIMITS: dict[str, float] = {
    "data.sec.gov": 10.0,  # SEC allows 10/s with User-Agent
    "efts.sec.gov": 10.0,
    "www.sec.gov": 10.0,
    "api.company-information.service.gov.uk": 2.0,  # Companies House: 600/5min
    "filings.xbrl.org": 2.0,
    "api.edinet-fsa.go.jp": 2.0,
    "opendart.fss.or.kr": 1.0,  # DART: 1000/day, be conservative
    "mops.twse.com.tw": 1.0,  # TWSE: no documented limit, be polite
    "www.twse.com.tw": 1.0,
    "dados.cvm.gov.br": 2.0,
    "www.cmfchile.cl": 1.0,
    "api.openfigi.com": 0.4,  # OpenFIGI: 25/min without key
}


def _extract_host(url: str) -> str:
    """Extract the hostname from a URL for per-host rate limiting."""
    try:
        from urllib.parse import urlparse

        return urlparse(url).hostname or "unknown"
    except Exception:
        return "unknown"


def _rate_limit_sleep(calls_per_second: float, host: str = "") -> None:
    """Per-host rate limiter: sleep if requests to this host are too fast.

    Enforces a minimum interval between API calls per host to respect
    each API's rate limits. Different APIs have very different limits
    (SEC: 10/s, OpenFIGI: 25/min).
    """
    if not host:
        host = "global"

    # Use host-specific rate limit if available, else the provided default
    effective_rate = _HOST_RATE_LIMITS.get(host, calls_per_second)
    if effective_rate <= 0:
        return

    min_interval = 1.0 / effective_rate
    now = time.time()
    last_time = _last_request_time_by_host.get(host, 0.0)
    elapsed = now - last_time
    if elapsed < min_interval:
        sleep_time = min_interval - elapsed
        logger.debug("Rate limiting [%s]: sleeping %.2fs", host, sleep_time)
        time.sleep(sleep_time)
    _last_request_time_by_host[host] = time.time()


# ---------------------------------------------------------------------------
# Core GET with retries + caching
# ---------------------------------------------------------------------------


def _retry_after_seconds(headers: Any, fallback: float) -> float:
    """Seconds to wait from a ``Retry-After`` header, or *fallback*.

    R501: RFC 7231 allows ``Retry-After`` to be EITHER a delay-seconds integer OR
    an HTTP-date. The previous code did ``float(retry_after)``, so an HTTP-date
    raised ``ValueError`` -- and because that call sits inside the retry loop but
    OUTSIDE the ``except requests.RequestException``, it escaped the function:
    measured, a 429 with ``Retry-After: Wed, 21 Oct 2026 07:28:00 GMT`` raised
    ``ValueError`` straight to the caller instead of retrying and finally raising
    ``HTTPError``. One bad header skipped the whole retry policy.
    """
    if not headers:
        return fallback
    raw = headers.get("Retry-After") if hasattr(headers, "get") else None
    if not raw:
        return fallback
    try:
        return float(raw)
    except (TypeError, ValueError):
        # Not delay-seconds; RFC 7231 also permits an HTTP-date, parsed below.
        logger.debug("Retry-After %r is not delay-seconds; trying HTTP-date", raw)
    try:
        import email.utils
        from datetime import UTC, datetime

        when = email.utils.parsedate_to_datetime(raw)
        if when is None:
            logger.debug("Retry-After %r has no parseable date; using backoff", raw)
            return fallback
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        delta = (when - datetime.now(UTC)).total_seconds()
        return max(0.0, delta)
    except (TypeError, ValueError, OverflowError) as exc:
        logger.debug("Retry-After %r unparseable (%s); using backoff", raw, exc)
        return fallback


def cached_get(
    url: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    cache_dir: str | None = None,
    ttl_hours: float | None = None,
) -> Any:
    """HTTP GET with disk caching and exponential-backoff retries.

    Parameters
    ----------
    url:
        Full request URL (API key should already be injected if needed).
    params:
        Optional query parameters.
    headers:
        Optional request headers.
    cache_dir:
        Directory for disk cache.  Defaults to ``cache/http``.
    ttl_hours:
        Cache freshness threshold.  Defaults to config value.

    Returns
    -------
    Parsed JSON response (dict or list).

    Raises
    ------
    HTTPError
        After all retries are exhausted.
    """
    cfg = get_global_config()
    max_retries: int = cfg.get("max_retries", 5)
    backoff: float = cfg.get("backoff_factor", 2.0)
    timeout: int = cfg.get("timeout_s", 30)
    retryable_codes: set = set(cfg.get("retry_on_status", [429, 500, 502, 503, 504]))

    # Per-host rate limiting: sleep between requests to respect API limits
    rate_limit = cfg.get("rate_limit_calls_per_second", 2.0)
    host = _extract_host(url)
    if rate_limit > 0:
        _rate_limit_sleep(rate_limit, host=host)

    if cache_dir is None:
        cache_dir = os.path.join(CACHE_DIR, "http")
    if ttl_hours is None:
        ttl_hours = cfg.get("http_cache_ttl_hours", 24)

    key = _cache_key(url, params)
    cached = _read_cache(cache_dir, key, ttl_hours)
    if cached is not None:
        logger.debug("Cache HIT for %s", url)
        return cached

    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        t0 = time.time()
        try:
            resp = requests.get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
            elapsed = time.time() - t0

            # Log the request
            _request_log.append(
                {
                    "url": _sanitise_url(url),
                    "status": resp.status_code,
                    "elapsed_s": round(elapsed, 3),
                    "attempt": attempt,
                    "cached": False,
                }
            )

            if resp.status_code == 200:
                data = resp.json()
                _write_cache(cache_dir, key, data)
                return data

            # Only retry on retryable status codes (429, 5xx per spec D.4)
            if resp.status_code not in retryable_codes:
                raise HTTPError(url, resp.status_code, resp.text[:200])

            # Respect Retry-After header
            wait = _retry_after_seconds(resp.headers, backoff**attempt)

            logger.warning(
                "HTTP %d on attempt %d/%d for %s -- retrying in %.1fs",
                resp.status_code,
                attempt,
                max_retries,
                _sanitise_url(url),
                wait,
            )
            last_exc = HTTPError(url, resp.status_code, resp.text[:200])
            time.sleep(wait)

        except requests.RequestException as exc:
            elapsed = time.time() - t0
            _request_log.append(
                {
                    "url": _sanitise_url(url),
                    "status": None,
                    "elapsed_s": round(elapsed, 3),
                    "attempt": attempt,
                    "cached": False,
                    "error": str(exc),
                }
            )
            last_exc = exc
            wait = backoff**attempt
            logger.warning(
                "Request error on attempt %d/%d: %s -- retrying in %.1fs",
                attempt,
                max_retries,
                exc,
                wait,
            )
            time.sleep(wait)

    raise HTTPError(
        url,
        getattr(last_exc, "status_code", 0),
        f"All {max_retries} retries exhausted: {last_exc}",
    )


# ---------------------------------------------------------------------------
# Core POST with retries + caching
# ---------------------------------------------------------------------------


def cached_post(
    url: str,
    json_data: dict | list | None = None,
    form_data: dict | None = None,
    headers: dict[str, str] | None = None,
    cache_dir: str | None = None,
    ttl_hours: float | None = None,
) -> Any:
    """HTTP POST with disk caching and exponential-backoff retries.

    Works like ``cached_get`` but for POST requests.  The cache key
    includes a hash of the request body so different payloads get
    separate cache entries.

    Parameters
    ----------
    url:
        Full request URL.
    json_data:
        JSON body (used with ``Content-Type: application/json``).
    form_data:
        Form-encoded body (used with ``Content-Type: application/x-www-form-urlencoded``).
    headers:
        Optional request headers.
    cache_dir:
        Directory for disk cache.  Defaults to ``cache/http``.
    ttl_hours:
        Cache freshness threshold.  Defaults to config value.

    Returns
    -------
    Parsed JSON response (dict or list).

    Raises
    ------
    HTTPError
        After all retries are exhausted.
    """
    cfg = get_global_config()
    max_retries: int = cfg.get("max_retries", 5)
    backoff: float = cfg.get("backoff_factor", 2.0)
    timeout: int = cfg.get("timeout_s", 30)
    retryable_codes: set = set(cfg.get("retry_on_status", [429, 500, 502, 503, 504]))

    # Per-host rate limiting
    rate_limit = cfg.get("rate_limit_calls_per_second", 2.0)
    host = _extract_host(url)
    if rate_limit > 0:
        _rate_limit_sleep(rate_limit, host=host)

    if cache_dir is None:
        cache_dir = os.path.join(CACHE_DIR, "http")
    if ttl_hours is None:
        ttl_hours = cfg.get("http_cache_ttl_hours", 24)

    # Cache key includes the POST body hash.
    # R501: the body TYPE must be part of the key. Measured: `json_data={"a":1}`
    # and `form_data={"a":1}` produced the SAME key ("cec73cc24693"), so the first
    # response cached and the second request was served from it -- two different
    # request encodings collapsing to one entry. `json_data or form_data` also
    # silently dropped an EMPTY json body (`{}` and `[]` are falsy) in favour of
    # form_data. Encode the kind next to the body.
    if json_data is not None:
        body_str = "json:" + json.dumps(json_data, sort_keys=True)
    else:
        body_str = "form:" + json.dumps(form_data or {}, sort_keys=True)
    key = _cache_key(url, None)
    key = hashlib.sha256((key + body_str).encode()).hexdigest()

    cached = _read_cache(cache_dir, key, ttl_hours)
    if cached is not None:
        logger.debug("Cache HIT (POST) for %s", url)
        return cached

    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        t0 = time.time()
        try:
            if json_data is not None:
                resp = requests.post(
                    url,
                    json=json_data,
                    headers=headers,
                    timeout=timeout,
                )
            else:
                resp = requests.post(
                    url,
                    data=form_data,
                    headers=headers,
                    timeout=timeout,
                )
            elapsed = time.time() - t0

            _request_log.append(
                {
                    "url": _sanitise_url(url),
                    "method": "POST",
                    "status": resp.status_code,
                    "elapsed_s": round(elapsed, 3),
                    "attempt": attempt,
                    "cached": False,
                }
            )

            if resp.status_code == 200:
                try:
                    data = resp.json()
                except Exception:
                    # Non-JSON response: return raw text
                    data = resp.text
                _write_cache(cache_dir, key, data)
                return data

            if resp.status_code not in retryable_codes:
                raise HTTPError(url, resp.status_code, resp.text[:200])

            wait = _retry_after_seconds(resp.headers, backoff**attempt)

            logger.warning(
                "HTTP %d (POST) on attempt %d/%d for %s -- retrying in %.1fs",
                resp.status_code,
                attempt,
                max_retries,
                _sanitise_url(url),
                wait,
            )
            last_exc = HTTPError(url, resp.status_code, resp.text[:200])
            time.sleep(wait)

        except requests.RequestException as exc:
            elapsed = time.time() - t0
            _request_log.append(
                {
                    "url": _sanitise_url(url),
                    "method": "POST",
                    "status": None,
                    "elapsed_s": round(elapsed, 3),
                    "attempt": attempt,
                    "cached": False,
                    "error": str(exc),
                }
            )
            last_exc = exc
            wait = backoff**attempt
            logger.warning(
                "POST error on attempt %d/%d: %s -- retrying in %.1fs",
                attempt,
                max_retries,
                exc,
                wait,
            )
            time.sleep(wait)

    raise HTTPError(
        url,
        getattr(last_exc, "status_code", 0),
        f"All {max_retries} retries exhausted: {last_exc}",
    )


# ---------------------------------------------------------------------------
# Request log accessors
# ---------------------------------------------------------------------------


def get_request_log() -> list[dict[str, Any]]:
    """Return a copy of the accumulated request log.

    Ledger R160: this docstring said "for metadata.json" and there is **no**
    `metadata.json` producer anywhere in the tree (grep: the only mention of that
    filename is this line). `flush_request_log` writes JSON-Lines instead, and it
    has no production caller -- see the module docstring.
    """
    return list(_request_log)


def clear_request_log() -> None:
    """Reset the request log (useful between test runs)."""
    _request_log.clear()


def flush_request_log(path: str = "cache/request_log.jsonl") -> None:
    """Persist the in-memory request log to disk as JSON-Lines.

    Stores request metadata in ``cache/request_log.jsonl``.

    Ledger R160: the docstring used to name "spec Section D.4" with the fields
    "endpoint, params hash, timestamp, status, latency, retries, error". Measured
    against the four append sites, the ACTUAL key set is
    ``url, status, elapsed_s, attempt, cached`` (plus ``method`` for POST and
    ``error`` on failure). There is no params hash, no timestamp and no retry
    count -- ``attempt`` is the attempt index, not a total. No "Section D.4" exists
    in any `plans/` document (grepped).

    Parameters
    ----------
    path:
        Output file path (appends if file exists).
    """
    import json
    from pathlib import Path

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    with open(out, "a", encoding="utf-8") as fh:
        for entry in _request_log:
            fh.write(json.dumps(entry, default=str) + "\n")

    count = len(_request_log)
    _request_log.clear()
    logger.info("Flushed %d request log entries to %s", count, out)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sanitise_url(url: str) -> str:
    """Strip API keys from a URL before logging.

    R250: it knew ONE parameter name (`apikey=`). Measured against the names clients
    actually use, `api_key=`, `token=`, `key=` and `crtfc_key=` were all left in clear
    -- and `key=` is the live case: `clients/gemini.py` builds its URL as
    `.../generateContent?key=<api_key>` and `clients/llm_base.py` logs
    `_sanitise_url(url)` in its retry warning, so a Gemini key went to the log verbatim
    (and `provenance._looks_like_secret` returns False for that key shape, so the
    provenance redaction does not catch it either).

    The rule is now stated as a property rather than a name list: any query parameter
    whose NAME looks like a credential, or whose VALUE is long enough to be one, is
    replaced -- so a new parameter name cannot silently re-open the hole. The
    `#fragment` and the rest of the URL are preserved.
    """
    import re

    _NAME = re.compile(
        r"(?i)^(apikey|api_key|key|token|access_token|secret|password|passwd|crtfc_key|auth)$"
    )
    base, hash_sep, fragment = url.partition("#")
    head, query_sep, query = base.partition("?")
    if not query_sep:
        return f"{head}{hash_sep}{fragment}"
    parts: list[str] = []
    for part in query.split("&"):
        name, eq, value = part.partition("=")
        if eq and (_NAME.match(name) or len(value) >= 20):
            parts.append(f"{name}=***")
        else:
            parts.append(part)
    return f"{head}?{'&'.join(parts)}{hash_sep}{fragment}"
