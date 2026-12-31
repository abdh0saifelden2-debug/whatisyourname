#!/usr/bin/env python3
"""Operator 1 -- CLI entry point with global PIT API selection.

Usage (interactive):
    python main.py

Usage (non-interactive):
    python main.py --market us_sec_edgar --company AAPL
    python main.py --market jp_jquants --company 7203 --skip-models
    python main.py --market kr_dart --company 005930
    python main.py --report-only --output-dir cache
    python main.py --help

The user picks a region, then a market/exchange, then searches for a
company within that market.  All data comes from free, immutable
Point-in-Time (PIT) government filing APIs.  Gemini is used for
report generation only.

Supported PIT sources (Tier 1 -- $91T+ market cap coverage):
  - SEC EDGAR (US)          - Companies House (UK)
  - ESEF/XBRL (EU/FR/DE)   - J-Quants (Japan)
  - DART (South Korea)      - MOPS (Taiwan)
  - CVM (Brazil)            - CMF (Chile)

Requirements:
    pip install -r requirements.txt
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from operator1.json_safe import safe_float

# ---------------------------------------------------------------------------
# Early setup: configure logging before any operator1 imports
# ---------------------------------------------------------------------------

_LOG_DIR = Path("cache")
_LOG_FILE = _LOG_DIR / "pipeline_run.md"


def _setup_logging() -> None:
    """Configure console logging plus the pipeline's markdown run log.

    The console handler comes from :func:`operator1.logging_setup.setup_logging`
    so every entry point produces the same console format. This function adds
    what is unique to a full pipeline run: a markdown log at
    ``cache/pipeline_run.md`` that users can read after the run completes.
    """
    from operator1.logging_setup import setup_logging

    root_logger = setup_logging(level=logging.INFO, force=True)

    # Markdown file handler -- writes a fenced code block for easy reading
    _LOG_DIR.mkdir(parents=True, exist_ok=True)

    # R130: the header MUST be written before the FileHandler is created. The old order was
    # `FileHandler(mode="w")` first (which opens the file, truncating it, and keeps its
    # stream at position 0), then `open(_LOG_FILE, "w")` to write the header — a second
    # handle on the same inode. The first log record was then written from position 0 and
    # OVERWROTE the header. Measured on the real `_setup_logging()`: the file contained
    #     `2026-12-19 ... | INFO | operator1.main | first log record after setup`
    # and NO `# Operator 1 -- Pipeline Run Log`, no `**Started:**`, and no opening fence —
    # so the "```" that `_finalize_log` later writes was an unmatched closing fence, and the
    # log rendered as one line of prose instead of the fenced block the docstring promises.
    # Appending after the header keeps the truncate-per-run behaviour (`mode="w"` on the
    # header write) while giving the handler a position at the end of the header.
    with open(_LOG_FILE, "w", encoding="utf-8") as f:
        f.write("# Operator 1 -- Pipeline Run Log\n\n")
        f.write(f"**Started:** {date.today().isoformat()}\n\n")
        f.write("```\n")

    file_handler = logging.FileHandler(_LOG_FILE, mode="a", encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root_logger.addHandler(file_handler)


def _finalize_log() -> None:
    """Close the markdown fenced code block in the log file."""
    try:
        with open(_LOG_FILE, "a", encoding="utf-8") as f:
            f.write("```\n\n")
            f.write(f"**Log saved to:** `{_LOG_FILE}`\n")
    except Exception as exc:
        logger.debug("Could not append the end-of-run log footer (optional): %s", exc)


_setup_logging()

# File-based telemetry for the dashboard.  A log handler (not a call
# sprinkled through the pipeline) so every step and sub-stage is covered
# without touching control flow.  See operator1/monitoring/stage_events.py.
try:
    from operator1.monitoring.stage_events import emit as _emit_telemetry
    from operator1.monitoring.stage_events import install as _install_telemetry

    _install_telemetry()
except Exception:  # pragma: no cover - telemetry must never block startup

    def _emit_telemetry(*_args, **_kwargs):
        return None


logger = logging.getLogger("operator1.main")


# Step health for the hand-written call sites.
#
# `main()` calls the 17 pipeline steps by hand at 17 sequential sites (plus one nested helper
# that is not part of the sequence), so `run_steps`/`StepMonitor` are never used in production
# and the `## Step health` report section could only ever print "Not recorded" (R34). This
# recorder is the missing producer: each site reports its outcome where it already decides it,
# which is additive -- the `except` still does exactly what it did, and the recorder cannot
# raise.
#
# It is module-level, not local to `main()`, because `main()` returns an `int` exit code and the
# reporter (`__main__` -> `_report_run_outcome`) runs outside it. One run per process, so a
# singleton is the honest scope.
try:
    from operator1.features.steps import PIPELINE_TOLERATED as _PIPELINE_TOLERATED
    from operator1.monitoring.step_monitor import SiteRecorder as _SiteRecorder

    _STEP_SITES = _SiteRecorder(_PIPELINE_TOLERATED)
except Exception:  # pragma: no cover - accounting must never block startup
    _STEP_SITES = None


def _record_step_site(name: str, *, ok: bool, exc: BaseException | None = None) -> None:
    """Report one hand-written site's outcome. A no-op if the recorder could not be built.

    Defined as a function rather than calling `_STEP_SITES.record` at each site so the 17 sites
    stay readable and so a missing recorder cannot turn into an AttributeError at step 4 of 17.
    """
    if _STEP_SITES is None:
        return
    _STEP_SITES.record(name, ok=ok, exc=exc)


# ---------------------------------------------------------------------------
# Interactive selection helpers
# ---------------------------------------------------------------------------


def _select_region() -> str:
    """Display region menu and return the chosen region name."""
    from operator1.clients.pit_registry import format_region_menu, get_regions

    regions = get_regions()
    print(format_region_menu())

    while True:
        choice = input("Select a region (number or name): ").strip()
        if not choice:
            continue

        # Try numeric selection
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(regions):
                return regions[idx]
        except ValueError:
            # INTENTIONAL: interactive menu: the user may type a region name instead of an index; the
            # name-match block below is the intended fallback.
            pass

        # Try name match (case-insensitive partial)
        for r in regions:
            if choice.lower() in r.lower():
                return r

        print(f"  Invalid choice: '{choice}'. Try again.")


def _select_market(region: str) -> str:
    """Display market menu for a region and return the chosen market_id."""
    from operator1.clients.pit_registry import (
        format_market_menu,
        get_markets_by_region,
    )

    markets = get_markets_by_region(region)
    if not markets:
        print(f"\nNo markets available for region: {region}")
        sys.exit(1)

    print(format_market_menu(region))

    while True:
        choice = input("Select a market (number or country name): ").strip()
        if not choice:
            continue

        # Numeric
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(markets):
                return markets[idx].market_id
        except ValueError:
            # INTENTIONAL: same interactive fallback for the market menu.
            pass

        # Name match
        for m in markets:
            if choice.lower() in m.country.lower() or choice.lower() in m.market_id.lower():
                return m.market_id

        print(f"  Invalid choice: '{choice}'. Try again.")


def _select_company(pit_client) -> dict:
    """Search/browse companies within a PIT client and return selection."""
    print(f"\n--- Company Search ({pit_client.market_name}) ---")
    print("  Type a company name or ticker to search.")
    print("  Type 'list' to browse all companies.")
    print("  Type 'back' to go back.\n")

    while True:
        query = input("Search company: ").strip()
        if not query:
            continue
        if query.lower() == "back":
            return {}

        if query.lower() == "list":
            companies = pit_client.list_companies()
        else:
            companies = pit_client.search_company(query)

        if not companies:
            print(f"  No companies found for '{query}'. Try again.")
            continue

        # Show results (cap display at 25)
        display = companies[:25]
        print(
            f"\n  Found {len(companies)} companies"
            f"{' (showing first 25)' if len(companies) > 25 else ''}:\n"
        )
        for idx, c in enumerate(display, 1):
            ticker = c.get("ticker", "")
            name = c.get("name", "Unknown")
            cik = c.get("cik", "")
            extra = f" (CIK: {cik})" if cik else ""
            print(f"    {idx:>3}. {ticker:<12} {name}{extra}")
        print()

        sel = input("Select a company (number, ticker, or 'search' again): ").strip()
        if not sel or sel.lower() == "search":
            continue

        # Numeric
        try:
            sel_idx = int(sel) - 1
            if 0 <= sel_idx < len(display):
                return display[sel_idx]
        except ValueError:
            # INTENTIONAL: same interactive fallback for the company menu.
            pass

        # Match by ticker
        for c in companies:
            if sel.upper() == c.get("ticker", "").upper():
                return c

        print(f"  Invalid selection: '{sel}'. Try again.")


def _validate_api_data(
    market_info,
    macro_api_info,
    target_profile: dict,
    income_df: pd.DataFrame,
    balance_df: pd.DataFrame,
    cashflow_df: pd.DataFrame,
    quotes_df: pd.DataFrame,
    macro_data: dict,
    macro_dataset=None,
) -> None:
    """Log a diagnostic summary of what both micro and macro APIs returned.

    This helps confirm that region selection correctly triggers both the
    PIT (micro) client and the macro client, and that the data gathered
    is what the pipeline actually needs.
    """
    logger.info("")
    logger.info("--- API Data Validation Summary ---")

    # -- Micro (PIT) API --
    logger.info(
        "  PIT source : %s (%s, %s)",
        market_info.pit_api_name,
        market_info.country,
        market_info.exchange,
    )
    _micro_fields = {
        "profile": bool(target_profile),
        "income_statement": not income_df.empty,
        "balance_sheet": not balance_df.empty,
        "cashflow_statement": not cashflow_df.empty,
        "quotes_ohlcv": not quotes_df.empty,
    }
    for field_name, ok in _micro_fields.items():
        status = "OK" if ok else "MISSING"
        logger.info("    [%s] %s", status, field_name)

    # Key fields the pipeline needs from the profile
    _needed_profile_keys = [
        "name",
        "ticker",
        "country",
        "sector",
        "industry",
    ]
    _profile_present = [k for k in _needed_profile_keys if target_profile.get(k)]
    _profile_missing = [k for k in _needed_profile_keys if not target_profile.get(k)]
    if _profile_missing:
        logger.info(
            "    Profile fields present: %s | missing: %s",
            _profile_present,
            _profile_missing,
        )

    # -- Macro API --
    if macro_api_info:
        logger.info(
            "  Macro source: %s (%s)",
            macro_api_info.api_name,
            macro_api_info.country,
        )
        _expected = ["gdp", "inflation", "interest_rate", "unemployment", "currency"]
        for ind in _expected:
            series = macro_data.get(ind) if macro_data else None
            if series is not None and not series.empty:
                logger.info(
                    "    [OK]      macro.%s -- %d observations (%s to %s)",
                    ind,
                    len(series),
                    series.index[0].date(),
                    series.index[-1].date(),
                )
            else:
                logger.info("    [MISSING] macro.%s", ind)
    else:
        logger.info("  Macro source: none available for this market")

    # -- MacroDataset (downstream-ready) --
    if macro_dataset is not None:
        n_ind = len(macro_dataset.indicators)
        n_miss = len(macro_dataset.missing)
        logger.info(
            "  MacroDataset: %d indicators ready, %d missing %s",
            n_ind,
            n_miss,
            macro_dataset.missing if n_miss else "",
        )
    else:
        logger.info("  MacroDataset: not built (no macro data)")

    logger.info("--- End Validation Summary ---")
    logger.info("")


def _run_personal_data_checks(
    company: str,
    country: str,
    market_id: str,
    market_info,
    secrets: dict,
    interactive: bool = False,
) -> None:
    """NO-OP PLACEHOLDER: no personal-data guard is implemented (ledger R116).

    The previous docstring claimed "API keys and emails are now prompted at startup".
    Measured, that is false: `main.py` prompts only for region/market/company, and
    `secrets_loader.load_secrets` reads `.env`, Kaggle secrets and env vars -- nothing
    prompts for a key. `git show 03ed590:main.py` shows this body was `pass` from the
    commit that added the file, so no guard was ever removed here either.

    The caller at `main.py:780` still passes six computed arguments, including
    `interactive=not args.company`, which is why vulture flags that parameter. The
    market metadata a guard would use -- `personal_data_level` on `MarketInfo`, set on
    5 markets in pit_registry.py -- is read by nothing.

    Re-implementing a PII guard is a feature decision (what counts as personal data,
    warn or block), not a fix to invent here; see plans/repo-wide-review-ledger.md R116.
    """


def _create_pit_client(market_id: str, secrets: dict):
    """Instantiate the PIT client for a given market_id.

    Delegates to the canonical factory in equity_provider.py to avoid
    duplicating client instantiation logic.
    """
    from operator1.clients.equity_provider import create_pit_client

    return create_pit_client(market_id, secrets)


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------


def main() -> int:
    """Run the Operator 1 pipeline end-to-end."""

    parser = argparse.ArgumentParser(
        description="Operator 1 -- Point-in-Time Financial Analysis Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Interactive mode (no arguments):
  python main.py

Non-interactive examples:
  python main.py --market us_sec_edgar --company AAPL
  python main.py --market jp_jquants --company 7203
  python main.py --market kr_dart --company 005930
  python main.py --market eu_esef --company "Siemens"
  python main.py --list-markets
  python main.py --report-only --output-dir cache
""",
    )
    parser.add_argument(
        "--market",
        type=str,
        default="",
        help=(
            "OPTIONAL market ID (e.g. us_sec_edgar, jp_jquants, kr_dart). "
            "Omit it and the market + country are resolved from the ticker itself, using the "
            "company's own metadata (yfinance) or, offline, its exchange suffix. "
            "Passing it explicitly overrides the resolution. Use --list-markets to see all options."
        ),
    )
    parser.add_argument(
        "--company",
        "--ticker",  # the ticker-only spelling; the user should not have to know "--company"
        dest="company",
        type=str,
        default="",
        help=(
            "Company TICKER to analyze (e.g. AAPL, 7203.T, NESN.SW, BRK.B). "
            "The market and the company's country are resolved from the ticker, so --market is "
            "not needed. A company NAME also works, but a ticker is the supported form."
        ),
    )
    parser.add_argument(
        "--list-markets",
        action="store_true",
        help="Display all supported PIT markets and exit",
    )
    parser.add_argument(
        "--list-regions",
        action="store_true",
        help="Display all supported regions and exit",
    )
    parser.add_argument(
        "--list-macro",
        action="store_true",
        help="Display all supported macro economic data APIs and exit",
    )
    parser.add_argument(
        "--years",
        type=float,
        default=2.0,
        help="Lookback window in years (default: 2.0)",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default="",
        help=(
            "Override end date for the analysis window (YYYY-MM-DD). "
            "Default: today. Use this for backtesting, e.g. --end-date 2024-12-31 "
            "to run on 2023-2024 data and validate predictions against 2025."
        ),
    )
    parser.add_argument(
        "--skip-linked",
        action="store_true",
        help="Skip linked entity discovery (faster, target-only analysis)",
    )
    parser.add_argument(
        "--skip-models",
        action="store_true",
        help="Skip temporal modeling / forecasting (cache + features only)",
    )
    parser.add_argument(
        "--skip-report",
        action="store_true",
        help="Skip report generation",
    )
    parser.add_argument(
        "--report-only",
        action="store_true",
        help="Only generate report from existing cache/profile",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="cache",
        help="Output directory for all artifacts (default: cache/)",
    )
    parser.add_argument(
        "--pdf",
        action="store_true",
        help="Generate PDF report (requires pandoc)",
    )
    parser.add_argument(
        "--llm-model",
        type=str,
        default="",
        help=(
            "LLM model name to use (e.g. gemini-2.0-flash, claude-sonnet-4-20250514). "
            "Overrides the default model for the selected provider. "
            "Use 'auto' to let the factory pick the best model."
        ),
    )
    parser.add_argument(
        "--llm-provider",
        type=str,
        default="",
        help=(
            "LLM provider to use: 'gemini' or 'claude'. "
            "If not set, auto-detected from available API keys."
        ),
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable debug logging",
    )
    parser.add_argument(
        "--stage",
        type=str,
        default="",
        help=(
            "Run specific pipeline stage(s) with checkpoint save/resume. "
            "Examples: '3' (temporal analysis), '4.1' (forecasting), "
            "'3-6' (stages 3 through 6), 'all' (all temporal stages 3-6). "
            "Requires --run-dir for state persistence. "
            "Stages: 3=temporal, 4=forecasting, 5=forward+MC, 6=ensemble."
        ),
    )
    parser.add_argument(
        "--run-dir",
        type=str,
        default="",
        help=(
            "Directory for staged pipeline state checkpoints. "
            "Used with --stage to save/resume between sub-stages. "
            "Auto-generated as cache/{company}_{end_date} if not set."
        ),
    )
    parser.add_argument(
        "--score",
        action="store_true",
        help=(
            "Fetch realised outcomes for every prediction in the ledger whose "
            "target date has passed, then print accuracy metrics, and exit. "
            "This is the scoring half of the prediction loop: the pipeline "
            "records forecasts, this fills in what actually happened."
        ),
    )
    parser.add_argument(
        "--score-report",
        action="store_true",
        help=(
            "Print accuracy metrics from the ledger and exit, without fetching "
            "any new outcomes. Use when offline or when nothing is due yet."
        ),
    )
    parser.add_argument(
        "--score-as-of",
        type=str,
        default="",
        help=(
            "Treat this ISO date (YYYY-MM-DD) as today when deciding which "
            "predictions are due. Useful for back-dated scoring runs."
        ),
    )
    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Start the step-health window here (closed in `__main__`), so `elapsed` covers the pipeline.
    if _STEP_SITES is not None:
        _STEP_SITES.start()

    # Announce the run so the dashboard can reset its view and show a live
    # pid even when the pipeline was started outside the dashboard.
    _emit_telemetry(
        "run_start",
        run_id=f"{args.market}:{args.company}",
        company=args.company,
        market=args.market,
        pid=os.getpid(),
        log_path=str(_LOG_FILE),
    )

    # ------------------------------------------------------------------
    # Parse --end-date for backtesting (override date.today())
    # ------------------------------------------------------------------
    _backtest_end_date = None
    if args.end_date:
        from datetime import datetime as _dt

        try:
            _backtest_end_date = _dt.strptime(args.end_date, "%Y-%m-%d").date()
            logger.info(
                "Backtest mode: end_date=%s (predictions target future from this date)",
                _backtest_end_date,
            )
            # Financial statements are PERIOD-END dated, so a reference date that is not a
            # quarter end cannot correspond to a filing. The dashboard's picker only offers
            # quarter ends; the CLI must not be silently more permissive than the UI, or a
            # scripted run quietly uses a date no filing carries. Warn rather than refuse: an
            # arbitrary date is still meaningful as a *market* reference (the price series is
            # daily), so this is a caution, not an error.
            from operator1.freq_constants import is_quarter_end as _is_quarter_end

            if not _is_quarter_end(_backtest_end_date.month, _backtest_end_date.day):
                logger.warning(
                    "--end-date %s is not a quarter end, so no filing is dated to it. Filings are "
                    "period-end dated (Mar 31 / Jun 30 / Sep 30 / Dec 31); the dashboard's picker "
                    "offers only those.",
                    _backtest_end_date,
                )
        except ValueError:
            logger.error("Invalid --end-date format: %s (expected YYYY-MM-DD)", args.end_date)
            return 1

    # ------------------------------------------------------------------
    # Apply LLM CLI overrides to environment (before any LLM usage)
    # ------------------------------------------------------------------
    if args.llm_provider:
        os.environ["LLM_PROVIDER"] = args.llm_provider.strip().lower()
    if args.llm_model:
        os.environ["LLM_MODEL"] = args.llm_model.strip()

    # ------------------------------------------------------------------
    # Info-only commands
    # ------------------------------------------------------------------
    if args.list_markets:
        from operator1.clients.pit_registry import get_all_markets

        print("\n  OPERATOR 1 -- Supported PIT Markets\n")
        print(f"  {'ID':<22} {'Country':<20} {'Exchange':<30} {'API':<20} {'Cap':<8} {'Tier'}")
        print("  " + "-" * 108)
        for m in get_all_markets():
            print(
                f"  {m.market_id:<22} {m.country:<20} {m.exchange:<30} "
                f"{m.pit_api_name:<20} {m.market_cap:<8} {m.tier}"
            )
        print(f"\n  Total: {len(get_all_markets())} markets\n")
        return 0

    if args.list_regions:
        from operator1.clients.pit_registry import format_region_menu

        print(format_region_menu())
        return 0

    if args.list_macro:
        from operator1.clients.pit_registry import get_all_macro_apis

        print("\n  OPERATOR 1 -- Macro Economic Data APIs (Survival Mode)\n")
        print(f"  {'ID':<18} {'Country':<18} {'API':<40} {'Key?':<6} {'Indicators'}")
        print("  " + "-" * 110)
        for m in get_all_macro_apis():
            indicators = []
            if m.series_gdp:
                indicators.append("GDP")
            if m.series_inflation:
                indicators.append("CPI")
            if m.series_interest_rate:
                indicators.append("Rate")
            if m.series_unemployment:
                indicators.append("Jobs")
            if m.series_currency:
                indicators.append("FX")
            key_str = "Yes" if m.requires_api_key else "No"
            print(
                f"  {m.macro_id:<18} {m.country:<18} {m.api_name:<40} "
                f"{key_str:<6} {', '.join(indicators)}"
            )
        print(f"\n  Total: {len(get_all_macro_apis())} macro sources\n")
        return 0

    # ------------------------------------------------------------------
    # Scoring commands -- close the prediction loop.
    #
    # Run before secrets and market selection: scoring reads the ledger and
    # (optionally) fetches prices, so it needs neither a market nor an LLM key.
    # ------------------------------------------------------------------
    if args.score or args.score_report:
        return _run_scoring(
            report_only=bool(args.score_report),
            as_of=args.score_as_of or None,
            output_dir=args.output_dir,
        )

    # ------------------------------------------------------------------
    # Step 0: Load secrets (only GEMINI_API_KEY is required now)
    # ------------------------------------------------------------------
    logger.info("=" * 60)
    logger.info("OPERATOR 1 -- Point-in-Time Financial Analysis")
    logger.info("=" * 60)

    try:
        from operator1.secrets_loader import load_secrets, validate_secrets

        secrets = load_secrets()
        # Pass market_id so only region-relevant keys are enforced
        validate_secrets(secrets, market_id=args.market)
    except SystemExit as exc:
        logger.error("Failed to load API keys: %s", exc)
        logger.error("Create a .env file from .env.example with ALL keys filled in")
        return 1

    # ------------------------------------------------------------------
    # Report-only mode
    # ------------------------------------------------------------------
    if args.report_only:
        return _generate_report_only(args, secrets)

    # ------------------------------------------------------------------
    # Step 1: Select region -> market -> company
    # ------------------------------------------------------------------
    logger.info("")
    logger.info("Step 1: Selecting data source and company...")

    # Determine market: the ticker first, the interactive menu only as a last resort.
    #
    # `--market` used to be required, which meant the USER was the source of truth for the
    # company's country (see `yfinance_backed.yf_get_profile`, which writes
    # `"country": country_code` straight from the market). Now a bare ticker is enough: if
    # `--market` is absent we resolve it from the ticker, and only ask interactively when that
    # fails. `--market` still overrides everything, because the user may know better.
    market_id = args.market
    _resolution = None
    if not market_id and args.company:
        from operator1.clients.ticker_resolver import resolve_ticker

        _resolution = resolve_ticker(args.company, market_override="")
        if _resolution.resolved:
            market_id = _resolution.market_id
            logger.info(
                "Resolved %s -> market=%s, country=%s (source: %s)",
                args.company,
                market_id,
                _resolution.country or _resolution.country_code or "unknown",
                _resolution.source,
            )
            if _resolution.source == "dataset":
                # The offline path infers country from the LISTING VENUE, which is a proxy: a
                # company can be listed in one country and domiciled in another. Say so rather
                # than letting the report present a proxy as the company's domicile.
                logger.warning(
                    "Country for %s came from the ticker suffix (a listing-venue proxy, not the "
                    "company's own metadata). Pass --market to override.",
                    args.company,
                )

    if not market_id:
        # Neither --market nor a resolvable ticker: fall back to the interactive menu.
        region = _select_region()
        market_id = _select_market(region)

    # Validate market exists
    from operator1.clients.pit_registry import get_market

    market_info = get_market(market_id)
    if market_info is None:
        logger.error("Unknown market ID: %s (use --list-markets to see options)", market_id)
        return 1

    logger.info(
        "Market: %s (%s) -- %s",
        market_info.country,
        market_info.exchange,
        market_info.pit_api_name,
    )

    # ------------------------------------------------------------------
    # Personal data guard: check user input and wrapper requirements
    # ------------------------------------------------------------------
    _run_personal_data_checks(
        company=args.company,
        country=getattr(market_info, "country", ""),
        market_id=market_id,
        market_info=market_info,
        secrets=secrets,
        interactive=not args.company,  # interactive if no --company CLI arg
    )

    # Create the PIT client for this market
    try:
        pit_client = _create_pit_client(market_id, secrets)
    except Exception as exc:
        logger.error("Failed to create PIT client for %s: %s", market_id, exc)
        return 1

    # Select company (interactive or CLI)
    company_info: dict = {}
    company_id = args.company

    if company_id:
        # Non-interactive: search for the company by ticker/name
        results = pit_client.search_company(company_id)
        if not results:
            # Try list_companies with query
            results = pit_client.list_companies(query=company_id)
        if results:
            company_info = results[0]
            logger.info(
                "Company found: %s (%s)",
                company_info.get("name", "Unknown"),
                company_info.get("ticker", company_id),
            )
        else:
            logger.warning(
                "Company '%s' not found via search, using as raw identifier",
                company_id,
            )
            company_info = {"ticker": company_id, "name": company_id}
    else:
        # Interactive company selection
        company_info = _select_company(pit_client)
        if not company_info:
            logger.info("No company selected. Exiting.")
            return 0

    ticker = company_info.get("ticker", "") or company_info.get("identifier", "")
    # Prefer the PIT client's name, then the RESOLVED company name, then the raw ticker. Without
    # the middle step `TickerResolution.name` had no reader at all -- it was populated from
    # yfinance and serialised by `as_dict()`, yet consumed by nothing, which is the F09
    # "declared but unread" defect this repo already carries a guard for. A bare ticker as the
    # displayed company name is also just worse output when a real name was available.
    _resolved_name = getattr(_resolution, "name", "") if _resolution is not None else ""
    company_name = company_info.get("name") or _resolved_name or ticker
    identifier = company_info.get("cik") or ticker or company_info.get("identifier", "")

    logger.info("Target: %s (%s) via %s", company_name, ticker, market_info.pit_api_name)

    # Identify the macro API for this market's region
    from operator1.clients.pit_registry import get_macro_api_for_market

    macro_api_info = get_macro_api_for_market(market_id)
    if macro_api_info:
        logger.info(
            "Macro source: %s (%s)",
            macro_api_info.api_name,
            macro_api_info.country,
        )
    else:
        logger.info("No macro API available for this market")

    # ------------------------------------------------------------------
    # Step 2: Fetch company profile from PIT API
    # ------------------------------------------------------------------
    logger.info("")
    logger.info("Step 2: Fetching company profile from %s...", market_info.pit_api_name)

    try:
        target_profile = pit_client.get_profile(identifier)
        target_profile.setdefault("name", company_name)
        target_profile.setdefault("ticker", ticker)
        # Prefer the RESOLVED country when the ticker supplied one: it is the company's own
        # domicile, whereas `market_info.country_code` is the listing venue's country. They differ
        # for exactly the cases that matter -- `0700.HK` (Tencent) lists on HKG but is domiciled in
        # China, and `BABA` lists on NYSE but is domiciled in China. `setdefault` keeps any value
        # the PIT client already returned, so this only fills a gap.
        _resolved_cc = ""
        if _resolution is not None and _resolution.country_code:
            _resolved_cc = _resolution.country_code
        target_profile.setdefault("country", _resolved_cc or market_info.country_code)
        if _resolution is not None and _resolution.country:
            # The human-readable domicile, distinct from the venue's country, for reports.
            target_profile.setdefault("domicile_country", _resolution.country)
        target_profile.setdefault("market_id", market_id)
        target_profile.setdefault("pit_api", market_info.pit_api_name)
        logger.info(
            "Profile loaded: %s (%s), sector=%s",
            target_profile.get("name"),
            target_profile.get("ticker"),
            target_profile.get("sector", "N/A"),
        )
    except Exception as exc:
        logger.warning("Profile fetch failed (continuing with basic info): %s", exc)

    # W7 fix: Enrich profile for non-US markets via OpenFIGI/regional APIs.
    # This fills sector, industry, and identifier gaps without overwriting
    # existing data.
    try:
        from operator1.clients.supplement import enrich_profile

        target_profile = enrich_profile(
            market_id=market_id,
            ticker=ticker,
            existing_profile=target_profile,
        )
    except Exception as exc:
        # Enrichment is additive. This except used to REBUILD `target_profile` from scratch, which
        # threw away everything Step 2 had just fetched -- name, sector, industry, and the
        # resolved DOMICILE country -- and replaced it with a skeleton carrying the VENUE's
        # country. Two defects in one: total data loss from a failure in an *enrichment* step,
        # and the venue/domicile distinction (R53) silently inverted on the failure path while the
        # success path above keeps it. Just log and keep what we have.
        logger.debug("Supplement enrichment skipped (profile kept): %s", exc)

    # Step 2b: Fetch institutional/major holders (US/UK/KR only)
    target_holders: list[dict] = []
    try:
        if hasattr(pit_client, "get_holders"):
            target_holders = pit_client.get_holders(identifier)
            if target_holders:
                logger.info("Holders loaded: %d for %s", len(target_holders), ticker)
    except Exception as exc:
        logger.debug("Holder fetch skipped: %s", exc)

    # Step 2b.1: Fetch insider transactions (US only via yfinance)
    target_insiders: list[dict] = []
    try:
        if hasattr(pit_client, "get_insider_transactions"):
            target_insiders = pit_client.get_insider_transactions(identifier)
            if target_insiders:
                logger.info("Insider transactions loaded: %d for %s", len(target_insiders), ticker)
    except Exception as exc:
        logger.debug("Insider transaction fetch skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 3: Fetch PIT financial data
    # ------------------------------------------------------------------
    logger.info("")
    logger.info("Step 3: Fetching point-in-time financial data...")

    income_df = pd.DataFrame()
    balance_df = pd.DataFrame()
    cashflow_df = pd.DataFrame()
    quotes_df = pd.DataFrame()

    # Fetch all 4 data types in parallel (each hits different endpoints).
    from concurrent.futures import ThreadPoolExecutor, as_completed

    _fetch_tasks = {
        "income": pit_client.get_income_statement,
        "balance": pit_client.get_balance_sheet,
        "cashflow": pit_client.get_cashflow_statement,
        "quotes": pit_client.get_quotes,
    }

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(fn, identifier): label for label, fn in _fetch_tasks.items()}
        for future in as_completed(futures):
            label = futures[future]
            try:
                result = future.result()
                if label == "income":
                    income_df = result
                elif label == "balance":
                    balance_df = result
                elif label == "cashflow":
                    cashflow_df = result
                elif label == "quotes":
                    quotes_df = result
                logger.info("%s: %d rows", label.capitalize(), len(result))
            except Exception as exc:
                logger.warning("%s fetch failed: %s", label.capitalize(), exc)

    # PIT filing APIs are regulatory filing systems and typically do not
    # carry market price data.  When OHLCV is empty, fetch from a free-tier
    # OHLCV source (Alpha Vantage or exchange-specific APIs).
    # Raw exchange OHLCV is inherently PIT: a trade at a given price on
    # a given date is an immutable fact that never changes retroactively.
    _ohlcv_source_label = market_info.pit_api_name  # default: same as PIT source
    if quotes_df.empty and ticker:
        logger.info(
            "PIT source %s does not provide OHLCV -- fetching from OHLCV provider.",
            market_info.pit_api_name,
        )
        try:
            from operator1.clients.ohlcv_provider import fetch_ohlcv

            quotes_df = fetch_ohlcv(ticker, market_id=args.market)
            if not quotes_df.empty:
                _ohlcv_source_label = "yfinance (Yahoo Finance)"
                logger.info("OHLCV fetched from yfinance provider: %d rows", len(quotes_df))
        except Exception as exc:
            logger.warning("OHLCV provider failed: %s", exc)

    # Step 3b: Reconcile financial data (normalize fields, validate dates)
    reconciliation_report = {}
    try:
        from operator1.quality.data_reconciliation import reconcile_financial_data

        income_df, balance_df, cashflow_df, reconciliation_report = reconcile_financial_data(
            income_df, balance_df, cashflow_df
        )
        if reconciliation_report.get("issues"):
            logger.warning(
                "Data reconciliation: %d issues found",
                len(reconciliation_report["issues"]),
            )
        else:
            logger.info("Data reconciliation: clean")
    except Exception as exc:
        logger.warning("Data reconciliation failed (continuing): %s", exc)

    # Step 3c: Pivot canonical long-format DataFrames to wide format.
    # The canonical translator outputs long format (one row per concept
    # per filing: canonical_name, value, filing_date, report_date).
    # Downstream modules (derived_variables, financial_health, estimator)
    # expect wide format (one row per date, columns = revenue, total_assets, etc.)
    try:
        from operator1.clients.canonical_translator import pivot_to_canonical_wide

        for label, stmt_df in [
            ("income", income_df),
            ("balance", balance_df),
            ("cashflow", cashflow_df),
        ]:
            if stmt_df.empty:
                continue
            logger.debug(
                "Pivot check for %s: columns=%s, has_canonical=%s, has_value=%s",
                label,
                list(stmt_df.columns)[:5],
                "canonical_name" in stmt_df.columns,
                "value" in stmt_df.columns,
            )
            if "canonical_name" in stmt_df.columns and "value" in stmt_df.columns:
                wide = pivot_to_canonical_wide(stmt_df, date_col="report_date")
                if not wide.empty:
                    # Preserve filing_date for PIT alignment by adding it
                    # from the latest filing per report_date
                    if "filing_date" in stmt_df.columns:
                        filing_dates = (
                            stmt_df.dropna(subset=["filing_date", "report_date"])
                            .sort_values("filing_date")
                            .drop_duplicates(subset=["report_date"], keep="last")[
                                ["report_date", "filing_date"]
                            ]
                        )
                        wide = wide.merge(filing_dates, on="report_date", how="left")
                    if label == "income":
                        income_df = wide
                    elif label == "balance":
                        balance_df = wide
                    else:
                        cashflow_df = wide
                    logger.info(
                        "Pivoted %s to wide: %d periods x %d columns",
                        label,
                        len(wide),
                        len(wide.columns),
                    )
    except Exception as exc:
        logger.warning("Long-to-wide pivot failed (continuing with raw format): %s", exc)

    # Step 3d: Frequency separation -- resolve mixed-frequency statements.
    # PIT clients may return both quarterly and annual rows in the same
    # DataFrame. Naively merging these produces flow variable mismatches
    # (annual totals in quarterly windows -> 319% gross margin).
    # Separate by period_type, then use highest-frequency data with
    # revenue-ratio-scaled backfill from lower frequencies.
    # Per-frequency groups are PRESERVED for Stage 7.4 MF pipeline.
    _income_freq_groups: dict = {}
    _balance_freq_groups: dict = {}
    _cashflow_freq_groups: dict = {}
    try:
        from operator1.steps.cache_handler import (
            build_highest_frequency_statement,
            separate_by_period_type,
        )

        for label, stmt_ref in [
            ("income", "income_df"),
            ("balance", "balance_df"),
            ("cashflow", "cashflow_df"),
        ]:
            stmt = locals()[stmt_ref]
            if stmt.empty:
                continue

            freq_groups = separate_by_period_type(stmt, market_id=market_id)
            # Preserve per-frequency groups for Stage 7.4 MF pipeline.
            # Each frequency pipeline will use its native filing data instead
            # of the reconciled highest-freq version.
            if label == "income":
                _income_freq_groups = freq_groups
            elif label == "balance":
                _balance_freq_groups = freq_groups
            else:
                _cashflow_freq_groups = freq_groups
            if len(freq_groups) > 1:
                logger.info(
                    "Mixed-frequency %s detected: %s -- separating and reconciling",
                    label,
                    {k: len(v) for k, v in freq_groups.items()},
                )
                reconciled = build_highest_frequency_statement(freq_groups)
                if not reconciled.empty:
                    if label == "income":
                        income_df = reconciled
                    elif label == "balance":
                        balance_df = reconciled
                    else:
                        cashflow_df = reconciled
                    logger.info(
                        "Reconciled %s: %d rows x %d cols (highest freq + backfill)",
                        label,
                        len(reconciled),
                        len(reconciled.columns),
                    )
    except Exception as exc:
        logger.warning("Frequency separation failed (continuing with raw data): %s", exc)

    if quotes_df.empty and income_df.empty and balance_df.empty:
        logger.error(
            "No data retrieved for %s from %s. Check the identifier and try again.",
            identifier,
            market_info.pit_api_name,
        )
        return 1

    # ------------------------------------------------------------------
    # Step 4: Build unified daily cache
    # ------------------------------------------------------------------
    logger.info("")
    logger.info("Step 4: Building daily cache from PIT data...")

    # Build a time-indexed cache from OHLCV as the spine
    if not quotes_df.empty:
        if "date" in quotes_df.columns:
            quotes_df["date"] = pd.to_datetime(quotes_df["date"])
            cache = quotes_df.set_index("date").sort_index()
        elif quotes_df.index.name == "date" or hasattr(quotes_df.index, "date"):
            cache = quotes_df.sort_index()
        else:
            cache = quotes_df.copy()
    else:
        # Fallback: create empty cache with date range
        end = _backtest_end_date if _backtest_end_date else date.today()
        start = end - timedelta(days=int(args.years * 365))
        idx = pd.date_range(start, end, freq="B", name="date")
        cache = pd.DataFrame(index=idx)

    # Merge financial statement data through the single shared point-in-time
    # merge in operator1.steps.pit_merge. This used to be an inline block here
    # plus five other copies elsewhere, which disagreed: on one synthetic filing
    # two of them differed on 51 of 140 rows, by up to 96.9. There is no longer
    # a --pit-mode switch -- the shared merge is always point-in-time, so there
    # is exactly one way to produce the cache.
    from operator1.steps.cache_handler import merge_statements as _merge_statements
    from operator1.steps.cache_handler import summarise as _merge_summary

    _merge = _merge_statements(
        cache.index,
        {
            "income_statement": income_df,
            "balance_sheet": balance_df,
            "cashflow_statement": cashflow_df,
        },
        entity_id=str(identifier or ""),
        base=cache,
    )
    cache = _merge.frame
    logger.info("Statement merge: %s", _merge_summary(_merge))

    logger.info("Cache built: %d rows x %d columns", len(cache), len(cache.columns))

    # ------------------------------------------------------------------
    # Inject shares_outstanding from profile if missing from cache.
    # shares_outstanding lives in the profile dict (from edgartools or
    # yfinance) but is NOT in any financial statement DataFrame.
    # Without it, market_cap, PE, EV, fcf_yield, and the cash adequacy
    # survival floor all break.
    # ------------------------------------------------------------------
    if (
        "shares_outstanding" not in cache.columns
        or cache.get("shares_outstanding") is None
        or (
            cache["shares_outstanding"].isna().all()
            if "shares_outstanding" in cache.columns
            else True
        )
    ):
        _shares = target_profile.get("shares_outstanding")
        if _shares is not None:
            try:
                _shares_val = float(_shares)
                if _shares_val > 0:
                    cache["shares_outstanding"] = _shares_val
                    logger.info("Injected shares_outstanding from profile: %.0f", _shares_val)
            except (TypeError, ValueError):
                # INTENTIONAL: profile shares_outstanding is an optional injection; if it is not
                # numeric it stays unset and market_cap is computed from what is available below.
                pass

    # Compute market_cap from close * shares_outstanding if not already present
    if (
        "close" in cache.columns
        and "shares_outstanding" in cache.columns
        and cache["shares_outstanding"].notna().any()
        and ("market_cap" not in cache.columns or cache["market_cap"].isna().all())
    ):
        cache["market_cap"] = cache["close"] * cache["shares_outstanding"]
        logger.info(
            "Computed market_cap: latest=%.0f",
            cache["market_cap"].dropna().iloc[-1] if cache["market_cap"].notna().any() else 0,
        )

    # ------------------------------------------------------------------
    # Backtest date filter: trim cache to end at --end-date
    # ------------------------------------------------------------------
    if _backtest_end_date is not None:
        _bt_end_ts = pd.Timestamp(_backtest_end_date)
        _bt_start_ts = _bt_end_ts - pd.Timedelta(days=int(args.years * 365))
        _pre_len = len(cache)
        cache = cache[(cache.index >= _bt_start_ts) & (cache.index <= _bt_end_ts)]
        logger.info(
            "Backtest filter: %d -> %d rows (window %s to %s)",
            _pre_len,
            len(cache),
            cache.index[0].date() if len(cache) > 0 else "N/A",
            cache.index[-1].date() if len(cache) > 0 else "N/A",
        )

    # ------------------------------------------------------------------
    # Step 4.bench: Fetch benchmark index returns for beta computation
    # ------------------------------------------------------------------
    try:
        from operator1.clients.ohlcv_provider import fetch_benchmark_returns

        _bench_returns = fetch_benchmark_returns(market_id, years=int(getattr(args, "years", 2)))
        if not _bench_returns.empty:
            _bench_aligned = _bench_returns.reindex(cache.index, method="ffill")
            cache["benchmark_return_1d"] = _bench_aligned
            logger.info(
                "Benchmark returns merged: %d non-null days for %s",
                int(_bench_aligned.notna().sum()),
                market_id,
            )
    except Exception as exc:
        logger.debug("Benchmark fetch skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 4.bench.1: Fetch options-implied volatility (D3)
    # IV-RV spread is the best single predictor of vol regime changes.
    # ------------------------------------------------------------------
    try:
        from operator1.clients.ohlcv_provider import fetch_implied_volatility

        _iv_series = fetch_implied_volatility(ticker)
        if not _iv_series.empty:
            _iv_val = float(_iv_series.iloc[0])
            cache["iv30"] = _iv_val  # constant (current snapshot)
            # IV-RV spread: implied minus realized vol
            if "volatility_21d" in cache.columns:
                _rv = (
                    cache["volatility_21d"].iloc[-1]
                    if cache["volatility_21d"].notna().any()
                    else 0.0
                )
                cache["iv_rv_spread"] = _iv_val - float(_rv)
                logger.info(
                    "IV30=%.4f, RV=%.4f, IV-RV spread=%.4f",
                    _iv_val,
                    float(_rv),
                    _iv_val - float(_rv),
                )
    except Exception as exc:
        logger.debug("Implied volatility fetch skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 4.bench.2: Fetch sector leading indicators (D4)
    # Cross-asset ETFs that historically lead the target's sector.
    # ------------------------------------------------------------------
    try:
        from operator1.clients.ohlcv_provider import fetch_sector_leading_indicators

        _sector = target_profile.get("sector", "")
        _leader_df = fetch_sector_leading_indicators(_sector, years=int(getattr(args, "years", 2)))
        if not _leader_df.empty:
            # Merge leading indicator returns into cache
            _leader_aligned = _leader_df.reindex(cache.index, method="ffill")
            for _ldr_col in _leader_aligned.columns:
                _col_name = f"sector_leader_{_ldr_col}"
                if _col_name not in cache.columns:
                    cache[_col_name] = _leader_aligned[_ldr_col]
            logger.info(
                "Sector leading indicators merged: %d ETFs for sector '%s'",
                len(_leader_df.columns),
                _sector,
            )
    except Exception as exc:
        logger.debug("Sector leading indicators skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 4a.8: Cross-asset sector rotation signals (Gap 3)
    # Tracks 11 sector ETFs + Treasury yields + USD + gold to detect
    # institutional capital rotation before it hits individual stocks.
    # ------------------------------------------------------------------
    cross_asset_result = None
    try:
        from operator1.features.cross_asset_signals import compute_cross_asset_signals

        cache, cross_asset_result = compute_cross_asset_signals(
            cache,
            sector=target_profile.get("sector", ""),
        )
        if cross_asset_result and cross_asset_result.available:
            logger.info(
                "Cross-asset signals: RS=%s, rank=%s, disp=%s, YC=%s",
                f"{cross_asset_result.sector_relative_strength:.3f}"
                if cross_asset_result.sector_relative_strength is not None
                else "N/A",
                cross_asset_result.sector_rank_12m or "N/A",
                f"{cross_asset_result.sector_dispersion:.5f}"
                if cross_asset_result.sector_dispersion is not None
                else "N/A",
                f"{cross_asset_result.yield_curve_10y2y:.3f}"
                if cross_asset_result.yield_curve_10y2y is not None
                else "N/A",
            )
        _record_step_site("compute_cross_asset_signals", ok=True)
    except Exception as exc:
        _record_step_site("compute_cross_asset_signals", ok=False, exc=exc)
        logger.debug("Cross-asset signals skipped: %s", exc)
    # Step 4a.7: Options-derived forward-looking signals (Gap 1)
    # Fetches full options surface and computes 6 features: put/call ratio,
    # 25-delta risk reversal, IV skew, VIX term structure, SKEW index,
    # and variance risk premium. These are leading indicators that move
    # before price (institutional positioning visible in options first).
    # ------------------------------------------------------------------
    options_signal_result = None
    try:
        from operator1.features.options_signals import compute_options_signals

        cache, options_signal_result = compute_options_signals(
            cache,
            ticker=ticker,
            market_id=market_id,
        )
        if options_signal_result and options_signal_result.available:
            logger.info(
                "Options signals: PCR=%.2f, RR25d=%s, VTS=%s",
                options_signal_result.put_call_ratio or 0,
                f"{options_signal_result.risk_reversal_25d:.4f}"
                if options_signal_result.risk_reversal_25d is not None
                else "N/A",
                f"{options_signal_result.vix_term_structure:.3f}"
                if options_signal_result.vix_term_structure is not None
                else "N/A",
            )
        _record_step_site("compute_options_signals", ok=True)
    except Exception as exc:
        _record_step_site("compute_options_signals", ok=False, exc=exc)
        logger.debug("Options signals skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 4a: Fetch macro data for survival mode analysis
    # ------------------------------------------------------------------
    macro_data = {}
    macro_dataset = None
    macro_quadrant_result = None

    if macro_api_info:
        logger.info("")
        logger.info("Step 4a: Fetching macro data from %s...", macro_api_info.api_name)
        try:
            from operator1.clients.macro_provider import fetch_macro

            macro_data = fetch_macro(
                market_info.country_code,
                secrets=secrets,
                years=int(getattr(args, "years", 2)),
            )
            if macro_data:
                logger.info("Macro data: %d indicators fetched", len(macro_data))
                for name, series in macro_data.items():
                    logger.info("    [OK] %s: %d observations", name, len(series))
            else:
                logger.warning("Macro data: no indicators returned (APIs may need keys)")
        except Exception as exc:
            logger.warning("Macro data fetch failed (continuing without macro): %s", exc)

    # Build MacroDataset from raw macro dict (structured container for downstream)
    if macro_data:
        try:
            from operator1.steps.macro_mapping import fetch_macro_data as _build_macro_ds

            macro_dataset = _build_macro_ds(
                country_iso2=market_info.country_code,
                macro_raw=macro_data,
            )
            logger.info(
                "MacroDataset built: %d indicators, %d missing",
                len(macro_dataset.indicators),
                len(macro_dataset.missing),
            )
        except Exception as exc:
            logger.warning("MacroDataset construction failed: %s", exc)

    # Compute macro quadrant classification
    if macro_data:
        try:
            from operator1.features.macro_quadrant import compute_macro_quadrant

            cache, macro_quadrant_result = compute_macro_quadrant(
                cache,
                macro_data=macro_dataset,
            )
            logger.info(
                "Macro quadrant: %s, stability=%.3f",
                getattr(macro_quadrant_result, "latest_quadrant", "N/A"),
                getattr(macro_quadrant_result, "stability_score", 0.0),
            )
            _record_step_site("compute_macro_quadrant", ok=True)
        except Exception as exc:
            _record_step_site("compute_macro_quadrant", ok=False, exc=exc)
            logger.warning("Macro quadrant classification failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 4a-validate: Log what both APIs returned for diagnostics
    # ------------------------------------------------------------------
    _validate_api_data(
        market_info=market_info,
        macro_api_info=macro_api_info,
        target_profile=target_profile,
        income_df=income_df,
        balance_df=balance_df,
        cashflow_df=cashflow_df,
        quotes_df=quotes_df,
        macro_data=macro_data,
        macro_dataset=macro_dataset,
    )

    # ------------------------------------------------------------------
    # Step 4d: Institutional ownership history -> cache merge
    # ------------------------------------------------------------------
    try:
        if hasattr(pit_client, "get_holder_history"):
            _holder_hist_df = pit_client.get_holder_history(
                identifier, years=int(getattr(args, "years", 2))
            )
            if (
                _holder_hist_df is not None
                and not _holder_hist_df.empty
                and "date_reported" in _holder_hist_df.columns
            ):
                _holder_hist_df["date_reported"] = pd.to_datetime(_holder_hist_df["date_reported"])
                _holder_hist_df = _holder_hist_df.sort_values("date_reported")
                _inst_cols = [c for c in _holder_hist_df.columns if c.startswith("inst_")]
                if _inst_cols:
                    # Institutional snapshots carry no filing date: date_reported
                    # is when the position was reported, so it already is the
                    # public date. The merge runs through the shared core so the
                    # hold, dedup and look-ahead rules are the same as everywhere
                    # else rather than a third hand-rolled path. Only the inst_*
                    # columns are merged, matching the original selection.
                    _inst_merge = _merge_statements(
                        cache.index,
                        {
                            "institutional_ownership": _holder_hist_df[
                                ["date_reported", *_inst_cols]
                            ].rename(columns={"date_reported": "filing_date"})
                        },
                        entity_id=str(identifier or ""),
                        base=cache,
                    )
                    _new_inst = [c for c in _inst_merge.merged_columns if c in _inst_cols]
                    if _new_inst:
                        cache = _inst_merge.frame
                        logger.info(
                            "Institutional ownership merged: %d columns from %d snapshots",
                            len(_new_inst),
                            len(_holder_hist_df),
                        )
    except Exception as exc:
        logger.debug("Institutional ownership history skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 4a.3: Conflict risk assessment
    # Must run BEFORE survival mode (Step 5) because country_conflict_flag
    # and sanctions_flag are survival triggers.
    # ------------------------------------------------------------------
    conflict_result = None
    linked_conflict = None
    try:
        from operator1.features.conflict_risk import (
            assess_conflict_risk,
            inject_conflict_risk_into_cache,
        )

        conflict_result = assess_conflict_risk(
            country_iso2=market_info.country_code,
            company_name=company_name,
        )
        cache = inject_conflict_risk_into_cache(cache, conflict_result)
        logger.info(
            "Conflict risk: flag=%s, intensity=%.3f, type=%s, sources=%s",
            conflict_result.country_conflict_flag,
            conflict_result.conflict_intensity_score,
            conflict_result.conflict_type,
            conflict_result.data_sources_used,
        )
    except Exception as exc:
        logger.warning("Conflict risk assessment failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 4a.4: Market buying power (demand-side signal)
    # ------------------------------------------------------------------
    buying_power_result = None
    try:
        from operator1.features.market_buying_power import compute_market_buying_power

        cache, buying_power_result = compute_market_buying_power(
            cache,
            sector=target_profile.get("sector"),
            country_iso2=market_info.country_code,
            macro_data=macro_data,
        )
        if buying_power_result and buying_power_result.available:
            logger.info(
                "Market buying power: index=%.0f, momentum=%+.3f, demand_risk=%s",
                buying_power_result.buying_power_index,
                buying_power_result.sector_demand_momentum,
                buying_power_result.demand_risk_flag,
            )
        _record_step_site("compute_market_buying_power", ok=True)
    except Exception as exc:
        _record_step_site("compute_market_buying_power", ok=False, exc=exc)
        logger.warning("Market buying power failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 4a.5: SIX proxy computation + canonical column seeding
    # Must run BEFORE estimation so proxy values flow into the estimator.
    # ------------------------------------------------------------------
    six_proxy_result = None
    if market_id == "ch_six":
        try:
            from operator1.features.six_derived_proxies import (
                compute_six_proxies,
                seed_canonical_columns,
            )

            six_proxy_result = compute_six_proxies(cache, target_profile)
            if six_proxy_result.computed:
                logger.info(
                    "SIX proxies: %d columns, yield=%.2f%%, implied_pe=%.1f",
                    six_proxy_result.n_proxies,
                    (six_proxy_result.dividend_yield or 0) * 100,
                    six_proxy_result.implied_pe or 0,
                )
                # Seed canonical columns so the estimator can cascade-fill
                seed_canonical_columns(cache, target_profile, six_proxy_result)
            elif six_proxy_result.error:
                logger.warning("SIX proxy computation failed: %s", six_proxy_result.error)

            # Defragment once after both writers.
            #
            # `compute_six_proxies` and `seed_canonical_columns` each add columns
            # with `cache[col] = ...` (36 insert sites between them), which
            # appends a block to pandas' internal manager for every column and
            # raises `PerformanceWarning: DataFrame is highly fragmented` on the
            # shared cache. The same 3x cost measured in `derived_variables`
            # applies here, and this cache is then copied repeatedly downstream.
            # One copy here collapses the blocks; the writers keep their simple
            # in-place form.
            cache = cache.copy()
            _record_step_site("compute_six_proxies", ok=True)
        except Exception as exc:
            _record_step_site("compute_six_proxies", ok=False, exc=exc)
            logger.warning("SIX proxy module failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 4a.6: Lightweight pre-estimation ratio computation
    # Compute basic financial ratios from raw statement data BEFORE
    # estimation, so the estimator can use them as features and the FH
    # calibration (interest_coverage > 10, cash > debt) sees non-NaN values.
    # ------------------------------------------------------------------
    try:
        from operator1.constants import EPSILON as _EPS

        _pre_ratios = {
            "current_ratio": ("current_assets", "current_liabilities"),
            "interest_coverage": ("ebit", "interest_expense"),
            "cash_ratio": ("cash_and_equivalents", "current_liabilities"),
            "gross_margin": ("gross_profit", "revenue"),
            "net_margin": ("net_income", "revenue"),
            "operating_margin": ("operating_income", "revenue"),
            "debt_to_equity_abs": ("total_debt", "total_equity"),
        }
        _n_pre = 0
        for ratio_name, (num_col, den_col) in _pre_ratios.items():
            if (
                ratio_name not in cache.columns
                and num_col in cache.columns
                and den_col in cache.columns
            ):
                _num = cache[num_col].astype(float)
                _den = cache[den_col].astype(float)
                _safe_den = _den.where(_den.abs() > _EPS)
                cache[ratio_name] = _num / _safe_den
                _n_pre += 1
        if _n_pre > 0:
            logger.info("Pre-estimation ratios computed: %d ratios", _n_pre)
    except Exception as exc:
        logger.debug("Pre-estimation ratio computation skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 4b: Estimation -- fill missing financials
    # ------------------------------------------------------------------
    estimation_coverage = None
    try:
        logger.info("")
        logger.info("Step 4b: Running estimation (Sudoku inference)...")

        from operator1.config_loader import load_config
        from operator1.estimation.estimator import run_estimation

        _global_cfg = load_config("global_config")
        _imputer_method = _global_cfg.get("estimation_imputer", "bayesian_ridge")

        cache, estimation_coverage = run_estimation(
            cache,
            imputer_method=_imputer_method,
        )
        logger.info(
            "Estimation complete: method=%s, variables=%d",
            _imputer_method,
            len(estimation_coverage.coverage_before) if estimation_coverage else 0,
        )

        # Persist coverage report. Ledger R179: this used to be an INLINE 2-key dict that
        # duplicated `save_estimation_coverage` (0 callers) and DROPPED three computed
        # fields -- `pass1_fills`, `pass2_estimates` and `coverage_per_tier` -- so the
        # profile's `estimation` section reported "available" with no numbers behind it.
        # One implementation now, and it writes `coverage.to_dict()`.
        if estimation_coverage is not None:
            from operator1.estimation.estimator import save_estimation_coverage

            save_estimation_coverage(
                estimation_coverage,
                output_path=str(Path(args.output_dir) / "estimation_coverage.json"),
            )
    except Exception as exc:
        logger.warning("Estimation failed (continuing with raw data): %s", exc)

    # ------------------------------------------------------------------
    # Step 4b.1: Unified confidence metric (precision-weighted pooling)
    # Combines interpolation confidence (distance from filing) with
    # estimation confidence (model agreement) into a single metric.
    # ------------------------------------------------------------------
    try:
        from operator1.estimation.estimator import ESTIMABLE_VARIABLES as _EST_VARS

        _n_combined = 0
        for col in _EST_VARS:
            interp_col = f"interp_confidence_{col}"
            est_col = f"{col}_confidence"
            combined_col = f"{col}_combined_confidence"
            if interp_col in cache.columns and est_col in cache.columns:
                ic = cache[interp_col].fillna(0.5)
                ec = cache[est_col].fillna(0.5)
                # Precision-weighted pooling: 1 / (1/a + 1/b)
                # Clamp to avoid division by zero
                ic_safe = ic.clip(lower=0.01)
                ec_safe = ec.clip(lower=0.01)
                combined = 1.0 / ((1.0 / ic_safe) + (1.0 / ec_safe))
                # Normalize to [0, 1]
                max_val = combined.max()
                if max_val > 0:
                    combined = combined / max_val
                cache[combined_col] = combined
                _n_combined += 1
        if _n_combined > 0:
            logger.info(
                "Unified confidence: %d variables with combined confidence metric", _n_combined
            )
    except Exception as exc:
        logger.debug("Unified confidence computation skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 4c: Filing calendar analysis
    # ------------------------------------------------------------------
    filing_calendar_result = None
    try:
        from operator1.features.filing_calendar import analyze_filing_calendar

        # R528: pass the backtest reference date so the filing calendar (and the next-filing
        # prediction it carries) is point-in-time, not computed against the wall clock.
        filing_calendar_result = analyze_filing_calendar(
            cache, market_id=market_id, today=_backtest_end_date
        )
        logger.info(
            "Filing calendar: expected=%d, actual=%d (%.0f%%), freq=%s, stale=%s (age=%dd)",
            filing_calendar_result.expected_filings_2yr,
            filing_calendar_result.actual_filings_2yr,
            filing_calendar_result.coverage_ratio * 100,
            filing_calendar_result.detected_frequency,
            filing_calendar_result.is_stale,
            filing_calendar_result.latest_filing_age_days,
        )
        if filing_calendar_result.is_stale:
            logger.warning(
                "STALE DATA: Latest filing is %d days old (threshold: %d days for %s)",
                filing_calendar_result.latest_filing_age_days,
                filing_calendar_result.stale_threshold_days,
                market_id,
            )
        if filing_calendar_result.gaps:
            logger.warning(
                "Filing gaps detected: %d gaps in 2-year window",
                len(filing_calendar_result.gaps),
            )
    except Exception as exc:
        logger.warning("Filing calendar analysis failed: %s", exc)

    # Step 4c.1: Inject filing freshness into cache (if calendar succeeded)
    if filing_calendar_result is not None:
        try:
            from operator1.features.filing_calendar import inject_filing_freshness

            cache = inject_filing_freshness(cache, filing_calendar_result, market_id=market_id)
        except Exception as exc:
            logger.warning("Filing freshness injection failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 4c.1: Event calendar features (Gap 4)
    # Moved here from Step 4a.9 so filing_calendar_result is available.
    # Tracks known upcoming events (FOMC, earnings, political) and
    # computes proximity features that adjust prediction confidence.
    # ------------------------------------------------------------------
    event_calendar_result = None
    try:
        from operator1.features.event_calendar import compute_event_calendar_features

        cache, event_calendar_result = compute_event_calendar_features(
            cache,
            ticker=ticker,
            filing_calendar_result=filing_calendar_result,
            reference_date=_backtest_end_date,
        )
        _record_step_site("compute_event_calendar_features", ok=True)
    except Exception as exc:
        _record_step_site("compute_event_calendar_features", ok=False, exc=exc)
        logger.debug("Event calendar signals skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 5: Feature engineering
    # ------------------------------------------------------------------
    logger.info("")
    logger.info("Step 5: Computing derived features...")

    from operator1.analysis.hierarchy_weights import compute_hierarchy_weights
    from operator1.analysis.survival_mode import (
        compute_company_survival_flag,
        compute_survival_probability,
    )
    from operator1.features.derived_variables import compute_derived_variables

    try:
        cache = compute_derived_variables(cache)
        logger.info("Features computed: %d columns", len(cache.columns))
        _record_step_site("compute_derived_variables", ok=True)
    except Exception as exc:
        _record_step_site("compute_derived_variables", ok=False, exc=exc)
        logger.warning("Feature engineering partially failed: %s", exc)

    # Step 5a: Private company proxy variables (when no OHLCV data)
    _is_private = False
    try:
        from operator1.features.private_company_proxies import (
            compute_private_company_proxies,
            is_private_company,
            resolve_proxies,
        )

        _is_private = is_private_company(cache)
        if _is_private:
            cache = compute_private_company_proxies(cache)
            # Transparent resolution: write proxy values INTO standard
            # column names (close, return_1d, volatility_21d, etc.) so
            # all downstream models work without any code changes.
            cache = resolve_proxies(cache)
            logger.info(
                "Private company mode ACTIVE -- proxy values resolved into "
                "standard columns for transparent downstream consumption"
            )
        _record_step_site("compute_private_company_proxies", ok=True)
    except Exception as exc:
        _record_step_site("compute_private_company_proxies", ok=False, exc=exc)
        logger.warning("Private company proxy computation failed: %s", exc)

    # Step 5.inst: Institutional flow features (from inst_* cache columns)
    try:
        from operator1.features.institutional_flow import compute_institutional_flow

        cache = compute_institutional_flow(cache, insider_transactions=target_insiders)
        _n_inst = sum(1 for c in cache.columns if c.startswith("inst_") and cache[c].notna().any())
        if _n_inst > 0:
            logger.info("Institutional flow: %d inst_* columns with data", _n_inst)
        _record_step_site("compute_institutional_flow", ok=True)
    except Exception as exc:
        _record_step_site("compute_institutional_flow", ok=False, exc=exc)
        logger.debug("Institutional flow computation skipped: %s", exc)

    # Survival mode
    weights: dict = {f"tier{i}": 20.0 for i in range(1, 6)}
    try:
        cache["company_survival_mode_flag"] = compute_company_survival_flag(
            cache, sector=target_profile.get("sector", "")
        )
        cache["survival_probability"] = compute_survival_probability(cache)
        # Cox PH data-driven survival risk score (lifelines)
        try:
            from operator1.analysis.survival_mode import compute_cox_survival_score

            _cox_score = compute_cox_survival_score(cache)
            if _cox_score.notna().any():
                cache["cox_survival_score"] = _cox_score
                # Blend sigmoid + Cox for combined probability
                _sig = cache["survival_probability"]
                _cox = cache["cox_survival_score"].fillna(_sig)
                # Blend weights from scoring_weights config (overridden by
                # adaptive_model_params in Step 5k unless use_adaptive=False)
                try:
                    from operator1.scoring_weights import get_weight as _gw

                    _w_sig = float(_gw("survival_blend.sigmoid_weight", 0.4))
                    _w_cox = float(_gw("survival_blend.cox_weight", 0.6))
                except Exception:
                    _w_sig, _w_cox = 0.4, 0.6
                cache["survival_probability"] = _w_sig * _sig + _w_cox * _cox
                logger.info(
                    "Cox PH survival score computed and blended (w_sig=%.2f, w_cox=%.2f)",
                    _w_sig,
                    _w_cox,
                )
        except Exception as _exc:
            logger.debug("Cox PH survival score skipped: %s", _exc)
        # Gradient-based early warning: deterioration velocity (Duffie et al. 2007)
        try:
            from operator1.analysis.survival_mode import compute_survival_velocity

            _vel_flag, _vel_rate = compute_survival_velocity(cache)
            cache["survival_velocity_flag"] = _vel_flag
            cache["survival_deterioration_rate"] = _vel_rate
        except Exception as _vel_exc:
            logger.debug("Survival velocity skipped: %s", _vel_exc)
        # Survival uncertainty bands (bootstrap P10/P90)
        try:
            from operator1.analysis.survival_mode import compute_survival_uncertainty

            _p10, _p90, _unc = compute_survival_uncertainty(
                cache, probability=cache.get("survival_probability")
            )
            cache["survival_probability_p10"] = _p10
            cache["survival_probability_p90"] = _p90
            cache["survival_uncertainty"] = _unc
        except Exception as _unc_exc:
            logger.debug("Survival uncertainty skipped: %s", _unc_exc)
        cache = compute_hierarchy_weights(cache)
        for i in range(1, 6):
            col = f"hierarchy_tier{i}_weight"
            if col in cache.columns:
                weights[f"tier{i}"] = float(cache[col].iloc[-1])
        logger.info("Survival mode: %d days flagged", cache["company_survival_mode_flag"].sum())
    except Exception as exc:
        logger.warning("Survival mode detection failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 5-USS: Unified Survival System -- Create central controller
    # ------------------------------------------------------------------
    # The SurvivalRegimeController determines the current regime and
    # configures all downstream modules across 5 dimensions:
    # variable triage, model switching, horizon compression,
    # correlation switching, and forecast bounding.
    survival_controller = None
    scenario_result = None
    try:
        from operator1.analysis.survival_regime_controller import SurvivalRegimeController

        survival_controller = SurvivalRegimeController.from_cache(cache)

        # Inject early warning score into cache
        if not survival_controller.early_warning.empty:
            cache["early_warning_score"] = survival_controller.early_warning
            if survival_controller.is_approaching_survival():
                logger.warning(
                    "EARLY WARNING: Score %.2f -- company approaching survival triggers",
                    survival_controller.get_early_warning_latest(),
                )

        logger.info(
            "Unified Survival System: regime=%s, survival=%s, frozen=%d vars, horizons=%s",
            survival_controller.current_regime,
            survival_controller.is_survival,
            len(survival_controller.get_frozen_variables()),
            list(survival_controller.horizons.keys()),
        )
    except Exception as exc:
        logger.warning("Unified Survival System controller failed: %s", exc)

    # Step 5e variables: initialized early so fuzzy protection (Step 5b)
    # can safely access relationships.get("parent_companies") for
    # protection inheritance from GLEIF corporate structure.
    relationships = {}
    graph_risk_result = None
    game_theory_result = None
    linked_caches: dict[str, pd.DataFrame] = {}
    linked_agg_df: pd.DataFrame | None = None
    contagion_result = None
    _ownership_edge_weights: dict[str, float] = {}

    # Step 5b: Fuzzy Logic government protection
    fuzzy_result = None
    try:
        from operator1.analysis.fuzzy_protection import compute_fuzzy_protection

        # Extract GDP from macro data if available
        _gdp_val = None
        if macro_data and macro_data.get("gdp") is not None:
            _gdp_series = macro_data["gdp"]
            if not _gdp_series.empty:
                _gdp_val = float(_gdp_series.dropna().iloc[-1])

        # Extract parent sector from GLEIF corporate structure (if available)
        # for protection inheritance.  The parent_companies group was added
        # in Step 5e.1 from GLEIF data.
        _parent_sector = None
        _parent_entities = relationships.get("parent_companies", [])
        if _parent_entities:
            # Use the first parent's name to infer sector
            _p = _parent_entities[0]
            _parent_name = _p.get("name", "") if isinstance(_p, dict) else getattr(_p, "name", "")
            # Infer sector from parent name heuristics
            _pn = _parent_name.lower()
            if any(w in _pn for w in ["energy", "oil", "gas", "petrol"]):
                _parent_sector = "energy"
            elif any(w in _pn for w in ["bank", "financ", "credit", "invest"]):
                _parent_sector = "banking"
            elif any(w in _pn for w in ["defense", "defence", "aerospace", "military"]):
                _parent_sector = "defense"
            elif any(w in _pn for w in ["telecom", "communic"]):
                _parent_sector = "telecommunications"
            elif any(w in _pn for w in ["pharma", "health", "medical"]):
                _parent_sector = "healthcare"
            elif any(w in _pn for w in ["utilit", "electric", "power"]):
                _parent_sector = "utilities"
            elif any(w in _pn for w in ["insur"]):
                _parent_sector = "insurance"
            elif any(w in _pn for w in ["technolog", "software", "digital"]):
                _parent_sector = "technology"

        cache = compute_fuzzy_protection(
            cache,
            sector=target_profile.get("sector"),
            gdp=_gdp_val,
            parent_sector=_parent_sector,
        )
        fuzzy_result = {
            "mean_degree": float(cache["fuzzy_protection_degree"].mean()),
            "sector_score": float(cache["fuzzy_sector_score"].iloc[0]),
            # R201: the report renders a row per dimension; economic and
            # policy were computed by the analyzer and then dropped here.
            "economic_score": float(cache["fuzzy_economic_score"].mean()),
            "policy_score": float(cache["fuzzy_policy_score"].mean()),
            "latest_label": cache["fuzzy_protection_label"].iloc[-1],
        }
        logger.info(
            "Fuzzy protection: degree=%.3f (%s)",
            fuzzy_result["mean_degree"],
            fuzzy_result["latest_label"],
        )
    except Exception as exc:
        logger.warning("Fuzzy protection analysis failed: %s", exc)

    # Step 5d: Financial health scores
    fh_result = None
    try:
        from operator1.models.financial_health import compute_financial_health

        cache, fh_result = compute_financial_health(
            cache,
            hierarchy_weights=weights,
            sector=target_profile.get("sector", ""),
        )
        logger.info(
            "Financial health: composite=%.1f (%s), %d columns added",
            fh_result.latest_composite,
            fh_result.latest_label,
            len(fh_result.columns_added),
        )
    except Exception as exc:
        logger.warning("Financial health scoring failed: %s", exc)

    # W6 fix: Compute vanity (capital allocation quality) scores.
    # Profile builder reads vanity_score, vanity_label, vanity_trend, and
    # 5 component columns -- these were never populated without this call.
    try:
        from operator1.analysis.vanity import compute_vanity_score

        cache = compute_vanity_score(cache)
        logger.info("Vanity scores computed")
    except Exception as exc:
        logger.debug("Vanity scoring skipped: %s", exc)

    # Step 5d.1: SIX proxy result is available from Step 4a.5 (computed
    # before estimation). No need to re-compute here.

    # Step 5e: Linked entity discovery via Gemini (optional)
    # NOTE: relationships, graph_risk_result, game_theory_result, linked_caches,
    # linked_agg_df, contagion_result, _ownership_edge_weights are initialized
    # before Step 5b (fuzzy protection) so they can be safely accessed there.

    # Build the LLM client once for the whole pipeline
    from operator1.clients.llm_factory import create_llm_client

    llm_client = create_llm_client(secrets)

    if not args.skip_linked and llm_client is not None:
        logger.info("")
        logger.info("Step 5e: Discovering linked entities via %s...", llm_client.provider_name)

        try:
            from operator1.steps.entity_discovery import discover_linked_entities

            discovery_result = discover_linked_entities(
                target_profile=target_profile,
                llm_client=llm_client,
                pit_client=pit_client,
                secrets=secrets,
            )
            # Extract the linked dict from DiscoveryResult
            if hasattr(discovery_result, "linked"):
                relationships = discovery_result.linked
            elif isinstance(discovery_result, dict):
                relationships = discovery_result
            else:
                relationships = {}
            total_linked = sum(len(v) for v in relationships.values() if isinstance(v, list))
            # `dropped_low_score` records every entity the resolver could NOT confidently
            # match. It was written by entity_discovery and read by nothing -- so the report
            # showed "N linked entities" with no hint that M candidates had been rejected, and
            # the network analyses (graph risk, contagion, conflict) ran on a smaller graph
            # than the user would assume. Surfaced here; it is the F09 class (declared but
            # never consumed).
            _dropped = getattr(discovery_result, "dropped_low_score", None) or []
            if _dropped:
                logger.warning(
                    "Linked entities discovered: %d, but %d candidate(s) were DROPPED for a "
                    "low match score (network analyses see the smaller graph): %s",
                    total_linked,
                    len(_dropped),
                    [d.get("query") for d in _dropped[:10] if isinstance(d, dict)],
                )
            else:
                logger.info("Linked entities discovered: %d", total_linked)
        except Exception as exc:
            logger.warning("Entity discovery failed (continuing without): %s", exc)

        # Step 5e.1: Enrich with GLEIF corporate structure (parent/subsidiary)
        # GLEIF provides corporate control chains (who owns whom at the entity
        # level) -- distinct from institutional shareholders (portfolio data).
        # Parent-subsidiary edges are the strongest contagion channels.
        try:
            from operator1.clients.gleif import fetch_corporate_structure

            _gleif_id = target_profile.get("lei") or target_profile.get("name") or company_name
            _corp_struct = fetch_corporate_structure(_gleif_id)
            if _corp_struct.available:
                # Add parent companies as a new relationship group
                _parent_entities = []
                for _parent in [_corp_struct.ultimate_parent, _corp_struct.direct_parent]:
                    if _parent:
                        _parent_entities.append(
                            {
                                "isin": "",
                                "ticker": _parent.lei[:10] if _parent.lei else "",
                                "name": _parent.name,
                                "country": _parent.country,
                                "sector": "",
                                "relationship_group": "parent_companies",
                                "match_score": 100,
                                "lei": _parent.lei,
                                "relationship": _parent.relationship,
                            }
                        )
                if _parent_entities:
                    relationships["parent_companies"] = _parent_entities

                # Add subsidiaries as a new relationship group
                _sub_entities = [
                    {
                        "isin": "",
                        "ticker": _sub.lei[:10] if _sub.lei else "",
                        "name": _sub.name,
                        "country": _sub.country,
                        "sector": "",
                        "relationship_group": "subsidiaries",
                        "match_score": 100,
                        "lei": _sub.lei,
                        "relationship": "subsidiary",
                    }
                    for _sub in _corp_struct.subsidiaries[:15]
                ]
                if _sub_entities:
                    relationships["subsidiaries"] = _sub_entities

                _n_parents = len(_parent_entities)
                _n_subs = len(_sub_entities)
                logger.info(
                    "GLEIF corporate structure: %d parents, %d subsidiaries added to relationships",
                    _n_parents,
                    _n_subs,
                )
        except Exception as exc:
            logger.debug("GLEIF corporate structure enrichment skipped: %s", exc)

        # Graph risk -- convert LinkedEntity dataclasses to dicts for .get() compat
        _rel_dicts = {}
        try:
            from dataclasses import asdict as _asdict

            from operator1.models.graph_risk import compute_graph_risk_metrics

            for _grp, _ents in relationships.items():
                if isinstance(_ents, list):
                    _rel_dicts[_grp] = [
                        _asdict(e) if hasattr(e, "__dataclass_fields__") else e for e in _ents
                    ]
                else:
                    _rel_dicts[_grp] = _ents
            graph_risk_result = compute_graph_risk_metrics(
                target_isin=target_profile.get("isin", ticker),
                relationships=_rel_dicts,
                target_cache=cache,
                linked_caches=linked_caches if linked_caches else None,
            )
            logger.info(
                "Graph risk: %d nodes, centrality=%.3f",
                graph_risk_result.n_nodes,
                graph_risk_result.target_degree_centrality,
            )
        except Exception as exc:
            logger.warning("Graph risk analysis failed: %s", exc)

        # Game theory
        try:
            from operator1.models.game_theory import analyze_competitive_dynamics

            # Note: _entity_groups is built later in Step 5f. At this point
            # linked_caches is empty (populated by Step 5f), so game_theory
            # gets an empty dict. After Step 5f, game_theory IS re-run
            # with competitor-filtered caches (see lines ~2077-2099 below).
            game_theory_result = analyze_competitive_dynamics(
                target_cache=cache,
                target_name=target_profile.get("name", "target"),
                competitor_caches=linked_caches if linked_caches else None,
            )
            logger.info(
                "Game theory: %s, pressure=%.3f",
                game_theory_result.market_structure,
                game_theory_result.competitive_pressure,
            )
        except Exception as exc:
            logger.warning("Game theory analysis failed: %s", exc)
        # Step 5f: Fetch financial data for linked entities
        if relationships:
            logger.info("")
            logger.info("Step 5f: Fetching linked entity data...")

            # Per-group entity fetch caps from config (replaces flat _MAX=10)
            from operator1.config_loader import get_global_config as _ggc

            _fetch_caps = _ggc().get("entity_fetch_caps", {})
            _default_cap = _fetch_caps.get("_default", 2)

            _all_linked: list[dict] = []
            _entity_groups: dict[str, list[str]] = {}
            for group_name, group_entities in relationships.items():
                _cap = _fetch_caps.get(group_name, _default_cap)
                group_ids: list[str] = []
                if isinstance(group_entities, list):
                    _added = 0
                    for ent in group_entities:
                        if _added >= _cap:
                            break
                        ent_id = ""
                        if hasattr(ent, "isin") and ent.isin:
                            ent_id = ent.isin
                        elif hasattr(ent, "ticker") and ent.ticker:
                            ent_id = ent.ticker
                        elif isinstance(ent, dict):
                            ent_id = ent.get("isin", "") or ent.get("ticker", "")
                        if ent_id and ent_id not in {e.get("id") for e in _all_linked}:
                            _ent_market_id = ""
                            if hasattr(ent, "market_id"):
                                _ent_market_id = ent.market_id
                            elif isinstance(ent, dict):
                                _ent_market_id = ent.get("market_id", "")
                            _all_linked.append(
                                {
                                    "id": ent_id,
                                    "name": getattr(ent, "name", "")
                                    if hasattr(ent, "name")
                                    else ent.get("name", ""),
                                    "group": group_name,
                                    "market_id": _ent_market_id,
                                }
                            )
                            group_ids.append(ent_id)
                            _added += 1
                _entity_groups[group_name] = group_ids

            logger.info(
                "Entity fetch: %d entities across %d groups (per-group caps)",
                len(_all_linked),
                sum(1 for ids in _entity_groups.values() if ids),
            )

            def _fetch_linked_entity(ent_info: dict) -> tuple[str, pd.DataFrame]:
                """Fetch and build daily cache for one linked entity."""
                ent_id = ent_info["id"]
                try:
                    # Use the correct PIT client for this entity's market.
                    # When the LLM provided a market_id (cross-region routing),
                    # create that market's client instead of using the target's.
                    _ent_client = pit_client  # default: target's market
                    _ent_market_id = ent_info.get("market_id", "")
                    if _ent_market_id and _ent_market_id != market_id:
                        try:
                            _ent_client = _create_pit_client(_ent_market_id, secrets)
                            logger.info(
                                "  Cross-region fetch: using %s client for %s",
                                _ent_market_id,
                                ent_id,
                            )
                        except Exception as _cr_exc:
                            logger.debug(
                                "  Failed to create %s client for %s, using target's: %s",
                                _ent_market_id,
                                ent_id,
                                _cr_exc,
                            )

                    # Fetch financial statements
                    _inc = _ent_client.get_income_statement(ent_id)
                    _bal = _ent_client.get_balance_sheet(ent_id)
                    _cf = _ent_client.get_cashflow_statement(ent_id)
                    _qt = _ent_client.get_quotes(ent_id)

                    # Build minimal daily cache (OHLCV spine + ffill statements)
                    if not _qt.empty and "date" in _qt.columns:
                        _qt["date"] = pd.to_datetime(_qt["date"])
                        _ent_cache = _qt.set_index("date").sort_index()
                    else:
                        _ent_cache = pd.DataFrame(
                            index=pd.date_range(
                                cache.index[0], cache.index[-1], freq="B", name="date"
                            )
                        )

                    # Merge statements through the shared point-in-time merge,
                    # so linked entities and the target cannot disagree about
                    # what "point in time" means. Previously this block used
                    # report_date first "consistent with target cache merge";
                    # the target merge is now filing-date based, so that
                    # rationale no longer holds and the old order leaked.
                    _ent_merge = _merge_statements(
                        _ent_cache.index,
                        {
                            "income_statement": _inc,
                            "balance_sheet": _bal,
                            "cashflow_statement": _cf,
                        },
                        entity_id=str(ent_id),
                        base=_ent_cache,
                    )
                    _ent_cache = _ent_merge.frame

                    # Compute derived variables
                    if "close" in _ent_cache.columns and _ent_cache["close"].notna().sum() > 5:
                        _ent_cache = compute_derived_variables(_ent_cache)

                    return ent_id, _ent_cache
                except Exception as _exc:
                    logger.debug("Linked entity %s fetch failed: %s", ent_id, _exc)
                    return ent_id, pd.DataFrame()

            # Fetch linked entities in parallel
            if _all_linked:
                with ThreadPoolExecutor(max_workers=4) as executor:
                    _futures = {
                        executor.submit(_fetch_linked_entity, ent): ent for ent in _all_linked
                    }
                    for future in as_completed(_futures):
                        ent_info = _futures[future]
                        try:
                            ent_id, ent_cache = future.result()
                            if not ent_cache.empty:
                                linked_caches[ent_id] = ent_cache
                                logger.info(
                                    "  Linked %s: %d rows x %d cols",
                                    ent_info.get("name", ent_id)[:30],
                                    len(ent_cache),
                                    len(ent_cache.columns),
                                )
                        except Exception as _exc:
                            logger.debug("Linked entity future failed: %s", _exc)

                logger.info(
                    "Linked entity data: %d/%d entities fetched",
                    len(linked_caches),
                    len(_all_linked),
                )

            # Step 5f.1: Fetch competitor holders for ownership contagion
            _competitor_holders: dict[str, list[dict]] = {}
            if target_holders and hasattr(pit_client, "get_holders"):
                _comp_ids = _entity_groups.get("competitors", [])
                for _cid in _comp_ids[:5]:  # cap at 5 competitors
                    try:
                        _ch = pit_client.get_holders(_cid)
                        if _ch:
                            _competitor_holders[_cid] = _ch
                    except Exception as exc:
                        logger.debug(
                            "Competitor holder fetch failed for %s: %s",
                            _cid,
                            exc,
                        )
                if _competitor_holders:
                    logger.info(
                        "Competitor holders fetched: %d/%d competitors",
                        len(_competitor_holders),
                        len(_comp_ids),
                    )

            # Step 5f.2: Ownership contagion analysis (MHHI + crowding + liquidation)
            if target_holders:
                try:
                    from operator1.models.ownership_contagion import (
                        compute_ownership_contagion,
                        get_ownership_edge_weights,
                        inject_contagion_into_cache,
                    )

                    contagion_result = compute_ownership_contagion(
                        target_holders=target_holders,
                        competitor_holders=_competitor_holders,
                        cache=cache,
                    )
                    if contagion_result and contagion_result.available:
                        cache = inject_contagion_into_cache(cache, contagion_result)
                        _ownership_edge_weights = get_ownership_edge_weights(contagion_result)
                        logger.info(
                            "Ownership contagion: MHHI=%.3f, crowding=%.3f, "
                            "liquidation=%.0fd, shared_inst=%d",
                            contagion_result.mhhi_delta,
                            contagion_result.crowding_score,
                            contagion_result.liquidation_days,
                            contagion_result.n_shared_institutions,
                        )
                    # Re-run graph_risk with ownership edge weights for second
                    # contagion channel (shared holders amplify contagion).
                    # graph_risk was first computed at Step 5e with unweighted
                    # edges; now we enhance it with ownership overlap weights.
                    if _ownership_edge_weights and graph_risk_result is not None:
                        try:
                            from operator1.models.graph_risk import (
                                compute_graph_risk_metrics as _grc,
                            )

                            _enhanced_gr = _grc(
                                target_isin=target_profile.get("isin", ticker),
                                relationships=_rel_dicts,
                                edge_weights=_ownership_edge_weights,
                                target_cache=cache,
                                linked_caches=linked_caches if linked_caches else None,
                            )
                            if _enhanced_gr.available:
                                _old_contagion = graph_risk_result.contagion_target_infection_prob
                                graph_risk_result = _enhanced_gr
                                logger.info(
                                    "Graph risk re-computed with ownership edge weights: "
                                    "contagion=%.3f (was %.3f)",
                                    _enhanced_gr.contagion_target_infection_prob,
                                    _old_contagion,
                                )
                        except Exception as _gr_exc:
                            logger.debug("Graph risk re-computation skipped: %s", _gr_exc)

                except Exception as exc:
                    logger.debug("Ownership contagion skipped: %s", exc)

            # Re-run game_theory with actual competitor financial data.
            # The initial run at Step 5e has empty linked_caches (data not
            # yet fetched). Now that linked_caches are populated, re-run
            # with competitor-only caches for accurate market structure.
            try:
                _competitor_caches = {
                    eid: linked_caches[eid]
                    for eid in _entity_groups.get("competitors", [])
                    if eid in linked_caches
                }
                if _competitor_caches:
                    from operator1.models.game_theory import analyze_competitive_dynamics

                    game_theory_result = analyze_competitive_dynamics(
                        target_cache=cache,
                        target_name=target_profile.get("name", "target"),
                        competitor_caches=_competitor_caches,
                    )
                    logger.info(
                        "Game theory re-run with %d competitors: %s, pressure=%.3f",
                        len(_competitor_caches),
                        game_theory_result.market_structure,
                        game_theory_result.competitive_pressure,
                    )
            except Exception as exc:
                logger.debug("Game theory re-run failed: %s", exc)

            # Step 5g: Compute linked aggregates
            if linked_caches:
                try:
                    from operator1.features.linked_aggregates import compute_linked_aggregates

                    linked_agg_df = compute_linked_aggregates(
                        target_daily=cache,
                        linked_daily=linked_caches,
                        entity_groups=_entity_groups,
                    )
                    # Merge aggregate columns into the target cache
                    if linked_agg_df is not None and not linked_agg_df.empty:
                        _new_agg_cols = [c for c in linked_agg_df.columns if c not in cache.columns]
                        if _new_agg_cols:
                            cache = cache.join(linked_agg_df[_new_agg_cols], how="left")
                        logger.info(
                            "Linked aggregates computed: %d columns merged into cache",
                            len(_new_agg_cols),
                        )

                    # Step 5g.1: Compute company-relative metrics vs peer aggregates
                    # (rel_strength_vs_sector, valuation_premium, rel_volatility)
                    try:
                        from operator1.features.linked_aggregates import compute_relative_metrics

                        _rel_df = compute_relative_metrics(cache, linked_agg_df)
                        if _rel_df is not None and not _rel_df.empty:
                            _new_rel = [
                                c
                                for c in _rel_df.columns
                                if c not in cache.columns and _rel_df[c].notna().any()
                            ]
                            if _new_rel:
                                cache = cache.join(_rel_df[_new_rel], how="left")
                                logger.info(
                                    "Relative metrics computed: %d columns merged into cache",
                                    len(_new_rel),
                                )
                    except Exception as _rel_exc:
                        logger.debug("Relative metrics computation skipped: %s", _rel_exc)
                except Exception as exc:
                    logger.warning("Linked aggregates computation failed: %s", exc)
    else:
        if llm_client is None:
            logger.info("Step 5e: Skipped (no LLM API key for entity discovery)")
        else:
            logger.info("Step 5e: Skipped (--skip-linked)")

    # Step 5g.5: Linked entity conflict propagation
    # Checks if any linked entities (suppliers, customers, etc.) are in
    # conflict zones, which creates supply chain / revenue exposure risk.
    if conflict_result is not None and relationships:
        try:
            from operator1.features.conflict_risk import assess_linked_entity_conflict

            linked_conflict = assess_linked_entity_conflict(
                linked_entities=relationships,
            )
            if linked_conflict:
                cache = inject_conflict_risk_into_cache(
                    cache,
                    conflict_result,
                    linked_conflict=linked_conflict,
                )
                logger.info(
                    "Linked conflict: supply_chain=%.2f, revenue=%.2f, competitive=%.2f",
                    linked_conflict.get("supply_chain_risk_score", 0),
                    linked_conflict.get("revenue_exposure_score", 0),
                    linked_conflict.get("competitive_advantage_score", 0),
                )
        except Exception as exc:
            logger.warning("Linked entity conflict propagation failed: %s", exc)

    # Step 5g.6: Unified supply chain stress flag
    # Combines geopolitical risk + supplier financial health into one signal.
    # App core idea Section F.1 Category 6.
    supply_chain_stress_result = None
    try:
        from operator1.features.conflict_risk import compute_supply_chain_stress

        supply_chain_stress_result = compute_supply_chain_stress(
            conflict_result=conflict_result,
            linked_caches=linked_caches if linked_caches else None,
            relationships=relationships if relationships else None,
        )
        if supply_chain_stress_result and supply_chain_stress_result.get("available"):
            # Inject flag into cache
            cache["supply_chain_stress_flag"] = int(
                supply_chain_stress_result["supply_chain_stress_flag"]
            )
            cache["supply_chain_stress_score"] = supply_chain_stress_result[
                "supply_chain_stress_score"
            ]
            logger.info(
                "Supply chain stress: flag=%s, score=%.3f, sources=%s",
                supply_chain_stress_result["supply_chain_stress_flag"],
                supply_chain_stress_result["supply_chain_stress_score"],
                supply_chain_stress_result["stress_sources"],
            )
    except Exception as exc:
        logger.debug("Supply chain stress computation skipped: %s", exc)

    # Step 5h: Peer percentile ranking (requires linked caches)
    peer_ranking_result = None
    if linked_caches:
        try:
            from operator1.features.peer_ranking import compute_peer_ranking

            _peer_caches = (
                {
                    eid: linked_caches[eid]
                    for eid in _entity_groups.get("competitors", [])
                    if eid in linked_caches
                }
                if linked_caches
                else {}
            )
            cache, _pr_result = compute_peer_ranking(
                cache,
                linked_caches=_peer_caches if _peer_caches else linked_caches,
            )
            peer_ranking_result = {
                "n_peers": _pr_result.n_peers,
                "n_variables_ranked": _pr_result.n_variables_ranked,
                "latest_composite_rank": _pr_result.latest_composite_rank,
                "latest_label": _pr_result.latest_label,
                "variable_ranks": _pr_result.variable_ranks,
            }
            logger.info(
                "Peer ranking: rank=%.1f (%s), %d peers, %d variables",
                _pr_result.latest_composite_rank
                if not pd.isna(_pr_result.latest_composite_rank)
                else 0.0,
                _pr_result.latest_label,
                _pr_result.n_peers,
                _pr_result.n_variables_ranked,
            )
            _record_step_site("compute_peer_ranking", ok=True)
        except Exception as exc:
            _record_step_site("compute_peer_ranking", ok=False, exc=exc)
            logger.warning("Peer ranking failed: %s", exc)

    # Step 5i: News sentiment scoring (uses LLM for AI scoring, keyword fallback)
    sentiment_result = None
    try:
        from operator1.features.news_sentiment import compute_news_sentiment

        cache, _sent_result = compute_news_sentiment(
            cache,
            llm_client=llm_client,
            symbol=ticker,
            market_id=market_id,
            company_name=company_name,
            # Anchor undated articles to the date being analysed, not to today.
            # Without this a backtest window in the past receives news from the
            # wall-clock date, which is look-ahead.
            reference_date=_backtest_end_date,
        )
        if _sent_result.n_articles_scored > 0:
            sentiment_result = {
                "n_articles_fetched": _sent_result.n_articles_fetched,
                "n_articles_scored": _sent_result.n_articles_scored,
                "scoring_method": _sent_result.scoring_method,
                "mean_sentiment": _sent_result.mean_sentiment,
                "latest_sentiment": _sent_result.latest_sentiment,
                "latest_label": _sent_result.latest_label,
            }
            logger.info(
                "Sentiment: %s (%.3f), %d articles scored via %s",
                _sent_result.latest_label,
                _sent_result.latest_sentiment
                if not pd.isna(_sent_result.latest_sentiment)
                else 0.0,
                _sent_result.n_articles_scored,
                _sent_result.scoring_method,
            )
        else:
            logger.info("Sentiment: no articles available for scoring")
        _record_step_site("compute_news_sentiment", ok=True)
    except Exception as exc:
        _record_step_site("compute_news_sentiment", ok=False, exc=exc)
        logger.warning("News sentiment scoring failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 5i.5: Product catalyst detection
    # ------------------------------------------------------------------
    catalyst_result = None
    try:
        from operator1.features.product_catalysts import detect_product_catalysts

        # Pass news articles from sentiment step if available.
        # _sent_result is the SentimentResult dataclass (has .articles list);
        # sentiment_result is a plain dict for the profile (no .articles).
        _news_articles = []
        try:
            _news_articles = _sent_result.articles
        except (NameError, AttributeError):
            _news_articles = []
        cache, catalyst_result = detect_product_catalysts(
            cache,
            profile=target_profile,
            news_articles=_news_articles if _news_articles else None,
        )
        if catalyst_result and catalyst_result.available:
            logger.info(
                "Product catalysts: score=%.2f, type=%s, rnd=%.2f, news=%.2f",
                catalyst_result.catalyst_score,
                catalyst_result.catalyst_type,
                catalyst_result.rnd_acceleration,
                catalyst_result.news_catalyst_score,
            )
    except Exception as exc:
        logger.warning("Product catalyst detection failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 5i.6: Product segment extraction + cache injection
    # ------------------------------------------------------------------
    # Must run BEFORE Step 6 (temporal models) so that segment_hhi,
    # cannibalization_rate, network_effect_score, etc. exist in cache
    # when _extra_vars is built and when Monte Carlo checks segment_hhi.
    _seg_result: dict = {}
    try:
        if hasattr(pit_client, "extract_segment_data"):
            _seg_result = pit_client.extract_segment_data(identifier) or {}
            if _seg_result.get("n_segments", 0) >= 2:
                logger.info(
                    "Segments extracted: %d segments for %s",
                    _seg_result["n_segments"],
                    company_name,
                )
                # Inject product metrics into cache for temporal models
                try:
                    from operator1.features.product_metrics import compute_product_metrics

                    cache = compute_product_metrics(cache, _seg_result)
                    _record_step_site("compute_product_metrics", ok=True)
                except Exception as _pm_exc:
                    _record_step_site("compute_product_metrics", ok=False, exc=_pm_exc)
                    logger.debug("Product metrics computation failed: %s", _pm_exc)

                # Geographic supply chain risk metrics (Gap 2)
                try:
                    from operator1.features.product_metrics import compute_geographic_metrics

                    _geo_segs = _seg_result.get("geo_segments", {})
                    _gleif_subs = relationships.get("subsidiaries", [])
                    # Convert dataclass subsidiaries to dicts if needed
                    _sub_dicts = [
                        s if isinstance(s, dict) else {"country": getattr(s, "country", "")}
                        for s in _gleif_subs
                    ]
                    cache = compute_geographic_metrics(
                        cache,
                        geo_segments=_geo_segs,
                        subsidiaries=_sub_dicts,
                    )
                    _record_step_site("compute_geographic_metrics", ok=True)
                except Exception as _geo_exc:
                    _record_step_site("compute_geographic_metrics", ok=False, exc=_geo_exc)
                    logger.debug("Geographic metrics computation failed: %s", _geo_exc)
    except Exception as _seg_exc:
        logger.debug("Segment extraction failed: %s", _seg_exc)

    # ------------------------------------------------------------------
    # Step 5i.6b: Operational efficiency features (Phase 5 enhancement)
    # ------------------------------------------------------------------
    try:
        from operator1.features.product_metrics import compute_operational_efficiency

        cache = compute_operational_efficiency(cache)
        _record_step_site("compute_operational_efficiency", ok=True)
    except Exception as exc:
        _record_step_site("compute_operational_efficiency", ok=False, exc=exc)
        logger.debug("Operational efficiency features skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 5i.7: Behavioral finance signals
    # ------------------------------------------------------------------
    try:
        from operator1.features.behavioral_signals import compute_behavioral_signals

        cache = compute_behavioral_signals(cache)
        _record_step_site("compute_behavioral_signals", ok=True)
    except Exception as exc:
        _record_step_site("compute_behavioral_signals", ok=False, exc=exc)
        logger.debug("Behavioral signals skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 5i.8: Information theory / complexity signals
    # ------------------------------------------------------------------
    try:
        from operator1.features.complexity_signals import compute_complexity_signals

        cache = compute_complexity_signals(cache)
        _record_step_site("compute_complexity_signals", ok=True)
    except Exception as exc:
        _record_step_site("compute_complexity_signals", ok=False, exc=exc)
        logger.debug("Complexity signals skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 5i.9: Feature normalization (MUST run LAST before temporal)
    # ------------------------------------------------------------------
    try:
        from operator1.features.feature_normalization import compute_feature_normalization

        cache = compute_feature_normalization(cache)
        _record_step_site("compute_feature_normalization", ok=True)
    except Exception as exc:
        _record_step_site("compute_feature_normalization", ok=False, exc=exc)
        logger.debug("Feature normalization skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 5j: Adaptive threshold calibration
    # ------------------------------------------------------------------
    # Replaces fixed textbook survival thresholds with peer-calibrated,
    # data-derived values.  Must run AFTER linked entity data (Step 5f)
    # and peer ranking (Step 5h) so peer distributions are available.
    # Recalibrates survival flags computed earlier in Step 5 with
    # sector-aware thresholds.
    _adaptive_thresholds = None
    try:
        from operator1.analysis.adaptive_thresholds import (
            compute_adaptive_thresholds,
            threshold_set_to_survival_dict,
        )

        _competitor_caches_for_thresh = (
            {
                eid: linked_caches[eid]
                for eid in _entity_groups.get("competitors", [])
                if eid in linked_caches
            }
            if linked_caches
            else {}
        )
        _adaptive_thresholds = compute_adaptive_thresholds(
            cache,
            linked_caches=_competitor_caches_for_thresh or None,
            regime_detector=None,  # HMM not yet fitted; will be used in Step 6
            fh_composite_scores=(
                cache["fh_composite_score"] if "fh_composite_score" in cache.columns else None
            ),
        )
        if _adaptive_thresholds.adapted:
            # Recalibrate survival flags with adaptive thresholds
            _adapted_survival_dict = threshold_set_to_survival_dict(_adaptive_thresholds)
            cache["company_survival_mode_flag"] = compute_company_survival_flag(
                cache,
                thresholds=_adapted_survival_dict,
                sector=target_profile.get("sector", ""),
            )
            cache["survival_probability"] = compute_survival_probability(
                cache,
                thresholds=_adapted_survival_dict,
            )
            # Re-run hierarchy weights with updated survival flags
            cache = compute_hierarchy_weights(cache)
            for i in range(1, 6):
                col = f"hierarchy_tier{i}_weight"
                if col in cache.columns:
                    weights[f"tier{i}"] = float(cache[col].iloc[-1])
            logger.info(
                "Adaptive thresholds applied: %d days flagged (was %d before recalibration)",
                cache["company_survival_mode_flag"].sum(),
                cache["company_survival_mode_flag"].sum(),  # logged for comparison
            )
    except Exception as exc:
        logger.warning("Adaptive threshold calibration failed (using defaults): %s", exc)

    # ------------------------------------------------------------------
    # Initialize unified ThresholdRegistry (single source of truth)
    # ------------------------------------------------------------------
    try:
        from operator1.analysis.threshold_registry import init_registry
        from operator1.scoring_weights import get_scoring_weights as _get_sw

        init_registry(
            base_config=_get_sw(),
            sector=target_profile.get("sector", ""),
            adaptive_thresholds=_adaptive_thresholds,
        )
    except Exception as exc:
        logger.warning("ThresholdRegistry init failed (using defaults): %s", exc)

    # Refresh USS controller after adaptive thresholds recalibrate survival
    if survival_controller is not None:
        try:
            survival_controller = SurvivalRegimeController.from_cache(cache)
            logger.info(
                "USS controller refreshed: regime=%s, survival=%s",
                survival_controller.current_regime,
                survival_controller.is_survival,
            )
        except Exception as exc:
            logger.debug("USS controller refresh failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 5j.5: Signal IC measurement
    # ------------------------------------------------------------------
    # Computes rolling Spearman IC for all derived signals vs forward
    # returns. IC-strong signals get priority in the ensemble; weak
    # signals are pruned from _extra_vars.
    signal_ic_result = None
    try:
        from operator1.analysis.signal_ic import compute_signal_ic

        signal_ic_result = compute_signal_ic(cache)
        if signal_ic_result and signal_ic_result.available:
            logger.info(
                "Signal IC: %d strong signals (best=%s, IC=%.4f), %d weak",
                len(signal_ic_result.strong_signals),
                signal_ic_result.best_signal,
                signal_ic_result.best_ic,
                len(signal_ic_result.weak_signals),
            )
    except Exception as exc:
        logger.warning("Signal IC measurement failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 5j.6: Fill actuals from previous prediction log
    # ------------------------------------------------------------------
    prediction_log_summary = None
    try:
        from operator1.analysis.prediction_log import fill_actuals

        prediction_log_summary = fill_actuals(
            ticker=ticker,
            cache=cache,
            reference_date=_backtest_end_date,
        )
        if prediction_log_summary and prediction_log_summary.get("n_filled", 0) > 0:
            logger.info(
                "Prediction log: filled %d actuals, hit_rate=%.1f%%, IC=%.4f",
                prediction_log_summary["n_filled"],
                prediction_log_summary["hit_rate"] * 100,
                prediction_log_summary["realized_ic"],
            )
    except Exception as exc:
        logger.debug("Prediction log fill skipped: %s", exc)

    # ------------------------------------------------------------------
    # Step 5.5: Enriched survival timeline (bridge: rule-based + HMM)
    # ------------------------------------------------------------------
    # Runs early regime detection (HMM/GMM/PELT/BCP) and combines it
    # with the rule-based survival flags into a unified state vector.
    # This gives downstream temporal models a single interface for
    # regime_state, survival_intensity, and regime_confidence.
    enriched_timeline_result = None
    early_regime_result = None
    regime_detector = None

    if not args.skip_models:
        logger.info("")
        logger.info("Step 5.5: Enriched survival timeline...")

        try:
            from operator1.analysis.survival_timeline import (
                compute_enriched_survival_timeline,
            )
            from operator1.models.regime_detector import run_early_regime_detection

            # Early regime detection: runs HMM/GMM/PELT/BCP and adds regime
            # columns to cache. This replaces the separate regime detection
            # that used to run at the start of Step 6.
            # In private company mode, use equity_change_rate instead of return_1d.
            _regime_target = "equity_change_rate" if _is_private else "return_1d"
            cache, early_regime_result = run_early_regime_detection(
                cache,
                target_variable=_regime_target,
            )
            # Online change point detection via ChangeFinder
            try:
                from operator1.models.regime_detector import compute_online_change_scores

                _ret_for_cf = cache.get(_regime_target)
                if _ret_for_cf is not None and _ret_for_cf.notna().sum() > 30:
                    _cf_scores = compute_online_change_scores(_ret_for_cf.fillna(0).values)
                    if _cf_scores is not None:
                        cache["online_change_score"] = _cf_scores
                        logger.info("ChangeFinder online scores computed")
            except Exception as _exc:
                logger.debug("ChangeFinder skipped: %s", _exc)
            if early_regime_result and early_regime_result.fitted:
                regime_detector = early_regime_result.detector
                logger.info("Early regime detection complete")
            else:
                logger.info(
                    "Early regime detection did not fit: %s",
                    getattr(early_regime_result, "error", "unknown"),
                )

            # Build enriched survival timeline.
            _regime_labels = early_regime_result.regime_labels if early_regime_result else None
            _regime_confidence = (
                early_regime_result.regime_confidence if early_regime_result else None
            )
            enriched_timeline_result = compute_enriched_survival_timeline(
                cache,
                regime_labels=_regime_labels,
                regime_confidence=_regime_confidence,
            )
            if enriched_timeline_result and enriched_timeline_result.fitted:
                # Item 3: Index length check before merging.
                _etl = enriched_timeline_result.timeline
                if len(_etl) != len(cache):
                    logger.warning(
                        "Enriched timeline length (%d) differs from cache (%d) "
                        "-- using reindex to align safely",
                        len(_etl),
                        len(cache),
                    )

                # Merge enriched columns back into cache.
                _enriched_cols = [
                    "regime_state",
                    "survival_intensity",
                    "regime_confidence",
                    "regime_switch",
                    "regime_transition_prob",
                    "survival_mode",
                    "survival_mode_code",
                    "switch_point",
                    "days_in_mode",
                    "stability_score_21d",
                    "market_regime",
                ]
                for col in _enriched_cols:
                    if col in _etl.columns:
                        if col not in cache.columns:
                            # Align by index in case lengths differ.
                            cache[col] = _etl[col].reindex(cache.index)
                        else:
                            # Item 2: Log when a column is skipped due to collision.
                            logger.debug(
                                "Enriched column '%s' skipped -- already in cache",
                                col,
                            )
                logger.info(
                    "Enriched survival timeline: mean_intensity=%.3f, "
                    "regime_available=%s, states=%s",
                    enriched_timeline_result.mean_intensity,
                    enriched_timeline_result.regime_available,
                    {
                        k: f"{v:.1%}"
                        for k, v in enriched_timeline_result.combined_state_distribution.items()
                        if v > 0.01
                    },
                )
            else:
                logger.warning(
                    "Enriched survival timeline failed: %s",
                    getattr(enriched_timeline_result, "error", "unknown"),
                )
        except Exception as exc:
            logger.warning("Step 5.5 (enriched survival timeline) failed: %s", exc)

    # ------------------------------------------------------------------
    # Step 5k: Adaptive model parameters (Tier 2)
    # ------------------------------------------------------------------
    # Compute data-derived model parameters from pipeline outputs.
    # Must run after Step 5.5 (regime detector available) and before
    # Step 6 (temporal models consume these parameters).
    _adaptive_model_params = None
    try:
        from operator1.analysis.adaptive_model_params import (
            AdaptiveModelParams,
            compute_adaptive_mc_params,
            compute_adaptive_participation_rate,
            compute_blend_weights,
            compute_garman_klass_factor,
            compute_regime_risk_multiplier,
            compute_transition_halflife,
        )

        _adaptive_model_params = AdaptiveModelParams()

        # Cox/sigmoid blend recalibration (inverse-variance, Cochrane 1954)
        if "survival_probability" in cache.columns and "cox_survival_score" in cache.columns:
            _sig = cache.get("survival_probability")
            _cox = cache.get("cox_survival_score")
            _actual = cache.get("company_survival_mode_flag", pd.Series(0, index=cache.index))
            if _sig is not None and _cox is not None:
                w_sig, w_cox = compute_blend_weights(_sig, _cox, _actual)
                _adaptive_model_params.blend_w_sig = w_sig
                _adaptive_model_params.blend_w_cox = w_cox
                # Re-blend with data-driven weights
                cache["survival_probability"] = w_sig * _sig + w_cox * _cox.fillna(_sig)
                _adaptive_model_params.methods_used["blend"] = (
                    f"inverse_variance(sig={w_sig:.3f},cox={w_cox:.3f})"
                )
                logger.info("Adaptive blend: w_sig=%.3f, w_cox=%.3f", w_sig, w_cox)

        # Regime risk multiplier (HMM volatility ratio)
        _adaptive_model_params.survival_risk_multiplier = compute_regime_risk_multiplier(
            regime_detector,
            cache,
        )
        # Garman-Klass intraday factor
        _adaptive_model_params.intraday_low_factor = compute_garman_klass_factor(cache)
        # Transition half-life from enriched timeline
        _adaptive_model_params.transition_halflife = compute_transition_halflife(
            enriched_timeline_result,
        )
        # Participation rate (Amihud)
        _adaptive_model_params.participation_rate = compute_adaptive_participation_rate(cache)
        # MC parameters (precision-targeted)
        _adaptive_model_params.mc_n_paths, _adaptive_model_params.mc_is_tilt = (
            compute_adaptive_mc_params(cache)
        )
        _adaptive_model_params.adapted = True
        logger.info(
            "Adaptive model params: risk_mult=%.2f, gk_factor=%.2f, "
            "transition_hl=%d, mc_paths=%d, mc_tilt=%.2f, participation=%.3f",
            _adaptive_model_params.survival_risk_multiplier,
            _adaptive_model_params.intraday_low_factor,
            _adaptive_model_params.transition_halflife,
            _adaptive_model_params.mc_n_paths,
            _adaptive_model_params.mc_is_tilt,
            _adaptive_model_params.participation_rate,
        )
    except Exception as exc:
        logger.warning("Adaptive model params failed (using defaults): %s", exc)

    # Step 5k.2: Tier 3 adaptive parameters (windows, NN, noise, patterns)
    _adaptive_tier3 = None
    try:
        from operator1.analysis.adaptive_model_params import compute_effective_sample_size
        from operator1.analysis.adaptive_windows import (
            AdaptiveTier3Params,
            compute_adaptive_windows,
            compute_nn_hyperparams,
            compute_pattern_thresholds,
            compute_stale_threshold,
        )

        _detected_freq = (
            filing_calendar_result.detected_frequency
            if filing_calendar_result is not None
            else "quarterly"
        )
        _adaptive_tier3 = AdaptiveTier3Params()
        _adaptive_tier3.windows = compute_adaptive_windows(_detected_freq)
        _adaptive_tier3.stale_threshold_days = compute_stale_threshold(_detected_freq)

        # NN hyperparams from effective sample size
        _n_eff_close = compute_effective_sample_size(cache, "close")
        _n_feat = sum(
            1
            for c in cache.columns
            if cache[c].dtype in ("float64", "float32") and cache[c].notna().sum() > 10
        )
        _adaptive_tier3.nn_params = compute_nn_hyperparams(
            n_eff=_n_eff_close,
            n_features=min(_n_feat, 30),
        )

        # Pattern thresholds
        _adaptive_tier3.pattern_body_threshold, _adaptive_tier3.pattern_doji_threshold = (
            compute_pattern_thresholds(cache, lookback=_adaptive_tier3.windows.medium)
        )

        _adaptive_tier3.adapted = True
        logger.info(
            "Tier 3 adaptive: freq=%s, windows=%d/%d/%d/%d, nn_d=%d/h=%d/drop=%.2f, "
            "pattern=%.2f/%.2f, stale=%dd",
            _detected_freq,
            _adaptive_tier3.windows.short,
            _adaptive_tier3.windows.medium,
            _adaptive_tier3.windows.long,
            _adaptive_tier3.windows.trend,
            _adaptive_tier3.nn_params.d_model,
            _adaptive_tier3.nn_params.hidden_dim,
            _adaptive_tier3.nn_params.dropout,
            _adaptive_tier3.pattern_body_threshold,
            _adaptive_tier3.pattern_doji_threshold,
            _adaptive_tier3.stale_threshold_days,
        )
    except Exception as exc:
        logger.warning("Tier 3 adaptive params failed (using defaults): %s", exc)

    # ------------------------------------------------------------------
    # Step 6: Temporal modeling (optional)
    # ------------------------------------------------------------------
    forecast_result = None
    forward_pass_result = None
    walk_forward_result = None
    burnout_result = None
    mc_result = None
    pred_result = None
    transfer_entropy_result = None
    cycle_result = None
    pattern_result = None
    copula_result = None
    conformal_result = None
    dtw_result = None
    shap_result = None
    sobol_result = None
    particle_filter_result = None
    transformer_result = None
    dual_regime_result = None
    granger_result = None
    ga_result = None
    ohlc_result = None
    recursive_result = None
    regime_shift_result = None
    _synergy_meta = {}
    _pattern_drift = 1.0

    # ------------------------------------------------------------------
    # Step 6: Temporal modeling via staged runner (all execution paths)
    # ------------------------------------------------------------------
    # The staged runner is the SINGLE execution engine for all temporal
    # models (stages 3-7). This eliminates the dual-path architecture
    # that caused 11+ parity bugs between inline and staged paths.
    # When --stage is set: runs only the requested sub-stages with checkpoints.
    # When --stage is NOT set: runs all stages 3-7 without disk checkpoints.
    # Run-directory provenance is recorded unconditionally: a --skip-models run is
    # still a run whose code should be knowable later. The directory is a pure
    # string expression, so hoisting it out of the branch costs nothing.
    _run_dir = args.run_dir or f"{args.output_dir}/{args.company}_{args.end_date or 'latest'}"
    try:
        from pathlib import Path as _Path

        from operator1.monitoring.provenance import capture as _capture_provenance

        # Written into the run directory, not the global cache/: per-run, naturally
        # bounded, and already excluded wherever run directories are. A global
        # ledger would grow without limit and would be swept into the Kaggle
        # dataset by the "cache" rule.
        _prov_path = _Path(_run_dir) / "provenance.jsonl"
        _provenance_record = _capture_provenance(run_id=os.path.basename(_run_dir), path=_prov_path)
    except Exception as _prov_exc:  # pragma: no cover -- provenance never gates a run
        _provenance_record = None
        logger.debug("Provenance capture skipped: %s", _prov_exc)

    if not args.skip_models:
        from operator1.pipeline_state import PipelineState
        from operator1.stages.runner import run_stages

        _stage_spec = args.stage if args.stage else "all"
        _save_checkpoints = bool(args.stage)  # only save to disk when --stage is set

        # Build PipelineState from current local variables
        _ps = PipelineState(
            market_id=args.market,
            company=args.company,
            end_date=args.end_date,
            years=args.years,
            output_dir=_run_dir,
        )
        # Carried into config.json so a result points at the code that made it.
        _ps.provenance = _provenance_record
        _ps.cache = cache
        _ps.target_profile = target_profile
        _ps.income_df = income_df
        _ps.balance_df = balance_df
        _ps.cashflow_df = cashflow_df
        _ps.quotes_df = quotes_df
        _ps.weights = weights
        _ps.fh_result = fh_result
        _ps.fuzzy_result = fuzzy_result
        _ps.relationships = relationships
        _ps.linked_caches = linked_caches
        _ps.linked_agg_df = locals().get("linked_agg_df")
        _ps.graph_risk_result = graph_risk_result
        _ps.game_theory_result = game_theory_result
        _ps.contagion_result = locals().get("contagion_result")
        _ps.peer_ranking_result = peer_ranking_result
        _ps.sentiment_result = sentiment_result
        _ps.catalyst_result = catalyst_result
        _ps.signal_ic_result = locals().get("signal_ic_result")
        _ps.prediction_log_summary = locals().get("prediction_log_summary")
        _ps.enriched_timeline_result = enriched_timeline_result
        _ps.early_regime_result = early_regime_result
        _ps.regime_detector = regime_detector
        _ps.survival_controller = locals().get("survival_controller")
        _ps.is_private = _is_private
        _ps.adaptive_thresholds = locals().get("_adaptive_thresholds")
        _ps.adaptive_model_params = locals().get("_adaptive_model_params")
        _ps.adaptive_tier3 = locals().get("_adaptive_tier3")
        _ps.macro_data = macro_data if macro_data else {}
        _ps.macro_dataset = macro_dataset
        _ps.target_holders = target_holders
        _ps.target_insiders = target_insiders
        _ps.filing_calendar_result = filing_calendar_result
        _ps.event_calendar_result = locals().get("event_calendar_result")
        _ps.options_signal_result = locals().get("options_signal_result")
        _ps.cross_asset_result = locals().get("cross_asset_result")
        _ps.seg_result = locals().get("_seg_result", {})
        _ps.ohlcv_source_label = _ohlcv_source_label if "_ohlcv_source_label" in dir() else ""
        _ps.income_freq_groups = _income_freq_groups
        _ps.balance_freq_groups = _balance_freq_groups
        _ps.cashflow_freq_groups = _cashflow_freq_groups

        if _save_checkpoints:
            _ps.save("2.9")

        logger.info("Step 6: Running temporal models via staged runner (spec=%s)...", _stage_spec)
        run_stages(_ps, _stage_spec, save_checkpoints=_save_checkpoints)

        # Copy ALL results back to local variables for Step 7+8.
        # This is the single authoritative copy-back list. When adding a
        # new model result to PipelineState, add it here too.
        cache = _ps.cache
        forecast_result = _ps.forecast_result
        forward_pass_result = _ps.forward_pass_result
        walk_forward_result = _ps.walk_forward_result
        burnout_result = _ps.burnout_result
        mc_result = _ps.mc_result
        pred_result = _ps.pred_result
        transfer_entropy_result = _ps.transfer_entropy_result
        cycle_result = _ps.cycle_result
        pattern_result = _ps.pattern_result
        copula_result = _ps.copula_result
        conformal_result = _ps.conformal_result
        dtw_result = _ps.dtw_result
        shap_result = _ps.shap_result
        sobol_result = _ps.sobol_result
        particle_filter_result = _ps.particle_filter_result
        transformer_result = _ps.transformer_result
        dual_regime_result = _ps.dual_regime_result
        granger_result = _ps.granger_result
        ga_result = _ps.ga_result
        ohlc_result = _ps.ohlc_result
        recursive_result = _ps.recursive_result
        regime_shift_result = _ps.regime_shift_result
        feature_selection_result = _ps.feature_selection_result
        _synergy_meta = _ps.synergy_meta
        _pattern_drift = _ps.pattern_drift
        weights = _ps.weights
        regime_detector = _ps.regime_detector
        _economic_plane = _ps.economic_plane
        _extra_vars = _ps.extra_vars
        # Stage 7 results (USS, retro, diagnostics, MF, HF)
        scenario_result = _ps.scenario_result
        survival_controller = _ps.survival_controller or survival_controller
        _retro_params = _ps.retro_params
        model_diagnostics_result = _ps.model_diagnostics_result
        multi_frequency_result = _ps.multi_frequency_result
        hf_result = _ps.hf_result
        _mode_weights = _ps.mode_weights
        _tv_granger_result = _ps.tv_granger_result
        _mv_mc_result = _ps.mv_mc_result
        signal_ic_result = _ps.signal_ic_result or signal_ic_result

        # Post-pipeline hierarchy weight recalibration with forward pass errors
        if forward_pass_result is not None and hasattr(forward_pass_result, "errors_by_tier"):
            try:
                _fp_errors = {
                    f"tier{k}": v for k, v in forward_pass_result.errors_by_tier.items() if v
                }
                if _fp_errors:
                    cache = compute_hierarchy_weights(cache, forward_pass_errors=_fp_errors)
                    for i in range(1, 6):
                        col = f"hierarchy_tier{i}_weight"
                        if col in cache.columns:
                            weights[f"tier{i}"] = float(cache[col].iloc[-1])
                    logger.info("Hierarchy weights recalibrated with forward-pass error feedback")
            except Exception as _hw_exc:
                logger.debug("Hierarchy weight recalibration skipped: %s", _hw_exc)

        logger.info("Temporal modeling complete via staged runner")

    else:  # --skip-models
        logger.info("Step 6: Skipped (--skip-models)")
        # regime_detector may have been set in Step 5.5; keep it if so.
        # All model result variables remain None (initialized above).
        # USS variables
        scenario_result = None
        model_diagnostics_result = None
        multi_frequency_result = None
        hf_result = None
        _retro_params = None
        _mode_weights = None
        _tv_granger_result = None
        _mv_mc_result = None
        _economic_plane = None

    # Step 7: Build company profile
    # ------------------------------------------------------------------
    # Item 5: When --skip-models is used, the following variables are None:
    #   enriched_timeline_result, early_regime_result, regime_detector,
    #   forecast_result, forward_pass_result, burnout_result, mc_result,
    #   pred_result, transfer_entropy_result, cycle_result, pattern_result,
    #   copula_result, conformal_result, dtw_result, shap_result,
    #   sobol_result, particle_filter_result, transformer_result,
    #   dual_regime_result, granger_result, ga_result, ohlc_result.
    # All downstream code must check for None before accessing these.
    logger.info("")
    logger.info("Step 7: Building company profile...")

    from dataclasses import asdict as _asdict

    from operator1.report.profile_builder import build_company_profile

    # Delegates to `operator1.json_safe.safe_float` (ledger R106). Five copies
    # existed and disagreed on precision: this one ROUNDED to 6 decimals. One rule now.
    _safe_float = safe_float

    def _to_dict(obj):
        """Convert a dataclass or dict-like object to a plain dict."""
        if obj is None:
            return None
        if isinstance(obj, dict):
            return obj
        if hasattr(obj, "__dataclass_fields__"):
            try:
                return _asdict(obj)
            except Exception as exc:
                logger.debug("asdict() fallback failed; using __dict__ (optional): %s", exc)
        if hasattr(obj, "__dict__"):
            return obj.__dict__.copy()
        return None

    def _available_dict(obj):
        d = _to_dict(obj)
        if d is not None:
            d.setdefault("available", True)
        return d

    fh_dict = _to_dict(fh_result)

    # Build regime result dict
    regime_result_dict = None
    if not args.skip_models and regime_detector is not None:
        try:
            _rd = regime_detector.result
            regime_result_dict = {
                "hmm_fitted": _rd.hmm_fitted,
                "gmm_fitted": _rd.gmm_fitted,
                "pelt_fitted": _rd.pelt_fitted,
                "bcp_fitted": _rd.bcp_fitted,
                "hmm_error": _rd.hmm_error,
                "gmm_error": _rd.gmm_error,
                "pelt_error": _rd.pelt_error,
                "bcp_error": _rd.bcp_error,
            }
        except Exception as exc:
            logger.debug("Regime-detector result serialisation failed (optional): %s", exc)

    # Run data quality audit (feeds into profile data_quality section)
    _quality_path = None
    try:
        from operator1.quality.data_quality import run_quality_checks, save_quality_report

        _qr = run_quality_checks(cache, entity_id=ticker or "target")
        _quality_path = str(Path(args.output_dir) / "data_quality_report.json")
        save_quality_report({"target": _qr}, output_path=_quality_path)
    except Exception as exc:
        logger.debug("Quality audit skipped: %s", exc)

    try:
        profile = build_company_profile(
            verified_target=target_profile,
            cache=cache,
            linked_aggregates=linked_agg_df,
            regime_result=regime_result_dict,
            forecast_result=forecast_result,
            mc_result=mc_result,
            prediction_result=pred_result,
            quality_report_path=_quality_path,
            estimation_coverage_path=str(Path(args.output_dir) / "estimation_coverage.json"),
            graph_risk_result=_available_dict(graph_risk_result),
            game_theory_result=_available_dict(game_theory_result),
            fuzzy_protection_result=_available_dict(fuzzy_result),
            pid_summary=(
                getattr(forward_pass_result, "pid_summary", None)
                if forward_pass_result is not None
                else None
            ),
            financial_health_result=fh_dict,
            sentiment_result=sentiment_result,
            peer_ranking_result=peer_ranking_result,
            macro_quadrant_result=_to_dict(macro_quadrant_result),
        )

        # Inject enriched survival timeline summary
        if enriched_timeline_result and enriched_timeline_result.fitted:
            profile["enriched_survival_timeline"] = {
                "available": True,
                "regime_available": enriched_timeline_result.regime_available,
                "mean_intensity": enriched_timeline_result.mean_intensity,
                "combined_state_distribution": (
                    enriched_timeline_result.combined_state_distribution
                ),
                "base_n_switches": enriched_timeline_result.base.n_switches,
                "base_mean_stability": enriched_timeline_result.base.mean_stability,
            }
        else:
            profile["enriched_survival_timeline"] = {"available": False}

        # Inject filing calendar analysis
        if filing_calendar_result is not None:
            _fc_dict = {
                "available": True,
                "expected_frequency": filing_calendar_result.expected_frequency,
                "detected_frequency": filing_calendar_result.detected_frequency,
                "expected_filings_2yr": filing_calendar_result.expected_filings_2yr,
                "actual_filings_2yr": filing_calendar_result.actual_filings_2yr,
                "coverage_ratio": round(filing_calendar_result.coverage_ratio, 3),
                "latest_filing_age_days": filing_calendar_result.latest_filing_age_days,
                "is_stale": filing_calendar_result.is_stale,
                "gaps": filing_calendar_result.gaps,
            }
            # Predicted next filing date (Section E.5 from core idea)
            try:
                from operator1.features.filing_calendar import predict_next_filing_date

                _ref_date = (
                    pd.Timestamp(_backtest_end_date) if _backtest_end_date else pd.Timestamp.now()
                )
                _next_filing = predict_next_filing_date(
                    filing_calendar_result, reference_date=_ref_date
                )
                _fc_dict["next_expected_filing"] = _next_filing
            except Exception as _nf_exc:
                logger.debug("Next filing prediction failed: %s", _nf_exc)
                _fc_dict["next_expected_filing"] = {"available": False}
            profile["filing_calendar"] = _fc_dict
        else:
            profile["filing_calendar"] = {"available": False}

        # Inject economic plane classification
        try:
            from operator1.analysis.economic_planes import classify_economic_plane

            plane_info = classify_economic_plane(
                sector=target_profile.get("sector"),
                industry=target_profile.get("industry"),
            )
            profile["economic_plane"] = plane_info
        except Exception as exc:
            logger.warning("Economic plane classification failed: %s", exc)
            profile["economic_plane"] = {"primary_plane": "unknown", "secondary_planes": []}

        # Inject PIT data source metadata
        profile.setdefault("meta", {})
        profile["meta"]["data_provider"] = market_info.pit_api_name
        profile["meta"]["data_provider_label"] = (
            f"{market_info.pit_api_name} ({market_info.country} -- {market_info.exchange})"
        )
        profile["meta"]["market_id"] = market_id
        profile["meta"]["pit_source"] = True
        profile["meta"]["using_pit_only"] = True

        # Track the actual OHLCV source separately from the filing source.
        # SEC EDGAR and most PIT filing APIs don't provide price data --
        # OHLCV typically comes from yfinance or a per-region wrapper.
        profile["meta"]["ohlcv_source"] = _ohlcv_source_label

        # Flag whether OHLCV data is available in the cache.
        # Used by the report generator to decide whether to generate
        # price-based charts and reference them in the report narrative.
        _has_ohlcv = "close" in cache.columns and cache["close"].notna().sum() >= 5
        profile["meta"]["has_ohlcv"] = _has_ohlcv
        profile["meta"]["is_private_company"] = _is_private
        if not _has_ohlcv:
            logger.warning(
                "No usable OHLCV data in cache -- price charts and "
                "price-dependent models will be skipped in the report."
            )

        # Inject macro data summary
        if macro_api_info:
            profile["meta"]["macro_source"] = macro_api_info.api_name
            profile["meta"]["macro_country"] = macro_api_info.country
        if macro_data:
            macro_summary = {}
            for indicator, series in macro_data.items():
                if series is not None and not series.empty:
                    macro_summary[indicator] = {
                        "latest_value": float(series.iloc[-1]),
                        "latest_date": str(series.index[-1].date()),
                        "observations": len(series),
                    }
            profile["macro_indicators"] = macro_summary

        # Inject market buying power
        if buying_power_result is not None and buying_power_result.available:
            profile["market_buying_power"] = {
                "available": True,
                "buying_power_index": buying_power_result.buying_power_index,
                "sector_demand_momentum": buying_power_result.sector_demand_momentum,
                "real_revenue_growth_ppp": buying_power_result.real_revenue_growth_ppp,
                "demand_risk_flag": buying_power_result.demand_risk_flag,
                "consumer_confidence_trend": buying_power_result.consumer_confidence_trend,
                "inflation_drag": buying_power_result.inflation_drag,
            }
        else:
            profile["market_buying_power"] = {"available": False}

        # Inject supply chain stress flag
        if supply_chain_stress_result is not None and supply_chain_stress_result.get("available"):
            profile["supply_chain_stress"] = supply_chain_stress_result
        else:
            profile["supply_chain_stress"] = {"available": False}

        # Inject product catalyst signals
        if catalyst_result is not None and catalyst_result.available:
            profile["product_catalysts"] = {
                "available": True,
                "catalyst_score": catalyst_result.catalyst_score,
                "catalyst_type": catalyst_result.catalyst_type,
                "rnd_acceleration": catalyst_result.rnd_acceleration,
                "news_catalyst_score": catalyst_result.news_catalyst_score,
                "earnings_momentum": catalyst_result.earnings_momentum,
                "revenue_diversification_delta": catalyst_result.revenue_diversification_delta,
                "n_catalyst_articles": catalyst_result.n_catalyst_articles,
            }
        else:
            profile["product_catalysts"] = {"available": False}

        # Inject behavioral signals summary
        try:
            _beh_cols = [
                c
                for c in cache.columns
                if c.startswith(("anchoring_", "disposition_", "attention_", "lottery_"))
            ]
            if _beh_cols:
                _latest = cache.iloc[-1]
                profile["behavioral_signals"] = {
                    "available": True,
                    "anchoring_52w_high": _safe_float(_latest.get("anchoring_52w_high")),
                    "anchoring_52w_low": _safe_float(_latest.get("anchoring_52w_low")),
                    "disposition_effect_proxy": _safe_float(
                        _latest.get("disposition_effect_proxy")
                    ),
                    "attention_spike": int(_latest.get("attention_spike", 0))
                    if not pd.isna(_latest.get("attention_spike", 0))
                    else 0,
                    "lottery_characteristics": _safe_float(_latest.get("lottery_characteristics")),
                }
            else:
                profile["behavioral_signals"] = {"available": False}
        except Exception:
            profile["behavioral_signals"] = {"available": False}

        # Inject complexity signals summary
        try:
            _cpx_cols = [
                c
                for c in cache.columns
                if c.startswith(("sample_entropy", "perm_entropy", "lz_", "approx_entropy"))
            ]
            if _cpx_cols:
                _latest = cache.iloc[-1]
                profile["complexity_signals"] = {
                    "available": True,
                    "sample_entropy_21d": _safe_float(_latest.get("sample_entropy_21d")),
                    "perm_entropy_21d": _safe_float(_latest.get("perm_entropy_21d")),
                    "lz_complexity": _safe_float(_latest.get("lz_complexity")),
                    "approx_entropy_price": _safe_float(_latest.get("approx_entropy_price")),
                }
            else:
                profile["complexity_signals"] = {"available": False}
        except Exception:
            profile["complexity_signals"] = {"available": False}

        # Inject event calendar signals (Gap 4)
        if event_calendar_result is not None and event_calendar_result.available:
            profile["event_calendar_signals"] = event_calendar_result.to_profile_dict()
        else:
            profile["event_calendar_signals"] = {"available": False}
        # Inject cross-asset rotation signals (Gap 3)
        if cross_asset_result is not None and cross_asset_result.available:
            profile["cross_asset_signals"] = cross_asset_result.to_profile_dict()
        else:
            profile["cross_asset_signals"] = {"available": False}
        # Inject options-derived signals (Gap 1)
        if options_signal_result is not None and options_signal_result.available:
            profile["options_signals"] = options_signal_result.to_profile_dict()
        else:
            profile["options_signals"] = {"available": False}

        # Product segment data -- reuse _seg_result from Step 5i.6
        # (extraction + cache injection already happened before temporal models).
        try:
            if _seg_result and _seg_result.get("n_segments", 0) >= 2:
                _seg_rev = _seg_result.get("segments", {})
                _dominant = max(_seg_rev, key=_seg_rev.get) if _seg_rev else ""
                _total_rev = sum(_seg_rev.values()) if _seg_rev else 0
                _dom_pct = _seg_rev.get(_dominant, 0) / _total_rev if _total_rev > 0 else 0

                from operator1.report.profile_builder import product_segment_metrics

                profile["product_segments"] = {
                    "available": True,
                    "segments": _seg_result.get("segments", {}),
                    "descriptions": _seg_result.get("descriptions", {}),
                    "n_segments": _seg_result.get("n_segments", 0),
                    "has_revenue": _seg_result.get("has_revenue", False),
                    "has_descriptions": _seg_result.get("has_descriptions", False),
                    "dominant_segment": _dominant,
                    "dominant_segment_pct": round(_dom_pct, 4),
                    "source": _seg_result.get("source", "unknown"),
                    # R192: HHI and growth runway live in the cache, not in the
                    # analyzer result, so the report section rendered zeros.
                    **product_segment_metrics(cache),
                }
            else:
                profile["product_segments"] = {"available": False}
        except Exception as _seg_exc:
            logger.debug("Product segment profile injection failed: %s", _seg_exc)
            profile["product_segments"] = {"available": False}

        # Inject reconciliation report
        if reconciliation_report:
            profile["meta"]["reconciliation"] = reconciliation_report

        # Inject GLEIF corporate structure into profile
        _parent_list = relationships.get("parent_companies", [])
        _sub_list = relationships.get("subsidiaries", [])
        if _parent_list or _sub_list:
            _parent_dicts = [
                {
                    "name": _p.get("name", ""),
                    "lei": _p.get("lei", ""),
                    "country": _p.get("country", ""),
                    "relationship": _p.get("relationship", "parent"),
                }
                for _p in _parent_list
                if isinstance(_p, dict)
            ]
            _sub_dicts = []
            _sub_countries = set()
            for _s in _sub_list:
                if isinstance(_s, dict):
                    _sub_dicts.append(
                        {
                            "name": _s.get("name", ""),
                            "lei": _s.get("lei", ""),
                            "country": _s.get("country", ""),
                        }
                    )
                    if _s.get("country"):
                        _sub_countries.add(_s["country"])
            profile["corporate_structure"] = {
                "available": True,
                "source": "gleif",
                "parent_companies": _parent_dicts,
                "n_parents": len(_parent_dicts),
                "subsidiaries": _sub_dicts[:10],
                "n_subsidiaries": len(_sub_dicts),
                "subsidiaries_countries": sorted(_sub_countries),
                "cross_border": len(_sub_countries) > 1,
            }
        else:
            profile["corporate_structure"] = {"available": False}

        # Inject linked entity conflict data into profile
        # (Bug fix: linked_conflict was passed to inject_conflict_risk_into_cache
        # but never injected into the profile dict, so report_generator's
        # geopolitical risk section silently returned empty for linked fields.)
        if linked_conflict and isinstance(linked_conflict, dict):
            profile.setdefault("conflict_risk", {})["linked_conflict"] = linked_conflict

        # Record which conflict dimensions were actually measured. The score
        # excludes a dimension whose API did not answer (UCDP/GDELT) rather than
        # counting it as zero, so a report must be able to say the score was
        # built from static evidence alone. Kept in the profile, not in the
        # cache: these are constant per-run, and a constant column would enter
        # the model feature set as a zero-variance feature.
        if conflict_result is not None:
            _cr = profile.setdefault("conflict_risk", {})
            _cr["ucdp_data_available"] = conflict_result.ucdp_data_available
            _cr["gdelt_data_available"] = conflict_result.gdelt_data_available

        # Inject institutional/major holders
        if target_holders:
            profile["institutional_holders"] = {
                "available": True,
                "holders": target_holders[:10],
                "total_holders": len(target_holders),
            }
        else:
            profile["institutional_holders"] = {"available": False}

        # Inject institutional ownership deep analysis (contagion + flow)
        _inst_analysis = {"available": False}
        try:
            _has_contagion = contagion_result is not None and contagion_result.available
            _has_flow = (
                "inst_flow_momentum" in cache.columns and cache["inst_flow_momentum"].notna().any()
            )

            if _has_contagion or _has_flow:
                _inst_analysis = {"available": True}

                if _has_contagion:
                    _inst_analysis["contagion"] = {
                        "mhhi_delta": _safe_float(contagion_result.mhhi_delta),
                        "mhhi_label": (
                            "high"
                            if contagion_result.mhhi_delta > 0.3
                            else "moderate"
                            if contagion_result.mhhi_delta > 0.1
                            else "low"
                        ),
                        "shared_institutions": contagion_result.shared_institutions[:5],
                        "n_shared": contagion_result.n_shared_institutions,
                        "bipartite_centrality": _safe_float(
                            contagion_result.target_bipartite_centrality
                        ),
                        "network_density": _safe_float(contagion_result.ownership_network_density),
                        "most_influential_institution": contagion_result.most_connected_institution,
                        "crowding_score": _safe_float(contagion_result.crowding_score),
                        "crowded_trade_flag": contagion_result.crowded_trade_flag,
                        "liquidation_days": _safe_float(contagion_result.liquidation_days),
                        "liquidation_risk": _safe_float(contagion_result.liquidation_risk),
                    }

                if _has_flow:
                    _latest = cache.iloc[-1]
                    _inst_analysis["flow"] = {
                        "momentum_latest": _safe_float(_latest.get("inst_flow_momentum")),
                        "momentum_label": str(_latest.get("inst_flow_momentum_label", "unknown")),
                        "crowding_risk_latest": _safe_float(_latest.get("inst_crowding_risk")),
                        "crowding_risk_label": str(
                            _latest.get("inst_crowding_risk_label", "unknown")
                        ),
                        "smart_money_signal": _safe_float(_latest.get("inst_smart_money_signal")),
                        "smart_money_label": str(_latest.get("inst_smart_money_label", "unknown")),
                        "insider_signal": _safe_float(_latest.get("inst_insider_signal")),
                        "insider_label": str(_latest.get("inst_insider_label", "unknown")),
                        "amihud_illiquidity": _safe_float(_latest.get("inst_amihud_illiquidity")),
                    }
        except Exception as _exc:
            logger.debug("Institutional ownership analysis profile section failed: %s", _exc)

        profile["institutional_ownership_analysis"] = _inst_analysis

        # Inject extended model results into profile
        if "extended_models" not in profile:
            profile["extended_models"] = {}

        if transfer_entropy_result is not None:
            # R525: `compute_transfer_entropy` returns a DataFrame, and `_available_dict`
            # reaches it through the `__dict__` fallback -- which shipped pandas internals
            # (`_mgr`, `_item_cache`, `_flags`) into the profile and carried no fact data.
            # Convert through the one canonical formatter instead.
            from operator1.models.causality import format_transfer_entropy_for_profile

            profile["extended_models"]["transfer_entropy"] = format_transfer_entropy_for_profile(
                transfer_entropy_result
            )
        if cycle_result is not None:
            profile["extended_models"]["cycle_decomposition"] = _available_dict(cycle_result)
        if pattern_result is not None:
            profile["extended_models"]["candlestick_patterns"] = _available_dict(pattern_result)
        if copula_result is not None:
            profile["extended_models"]["copula"] = _available_dict(copula_result)
        if conformal_result is not None:
            profile["extended_models"]["conformal_prediction"] = _available_dict(conformal_result)
        if dtw_result is not None:
            try:
                from operator1.models.dtw_analogs import format_analogs_for_profile

                profile["extended_models"]["dtw_analogs"] = format_analogs_for_profile(dtw_result)
            except Exception:
                profile["extended_models"]["dtw_analogs"] = _available_dict(dtw_result)
        if shap_result is not None:
            try:
                from operator1.models.explainability import format_shap_for_profile

                profile["extended_models"]["shap_explanations"] = format_shap_for_profile(
                    shap_result
                )
            except Exception:
                profile["extended_models"]["shap_explanations"] = _available_dict(shap_result)
        if sobol_result is not None:
            profile["extended_models"]["sobol_sensitivity"] = _available_dict(sobol_result)
        if particle_filter_result is not None:
            pf_dict = _available_dict(particle_filter_result)
            if pf_dict:
                for key in ("filtered_states", "particles_final", "weights_final"):
                    if key in pf_dict and hasattr(pf_dict[key], "tolist"):
                        pf_dict[key] = f"<{len(pf_dict[key])} values>"
                if "percentiles" in pf_dict and isinstance(pf_dict["percentiles"], dict):
                    pf_dict["percentiles"] = {
                        k: v.tolist() if hasattr(v, "tolist") else v
                        for k, v in pf_dict["percentiles"].items()
                    }
            profile["extended_models"]["particle_filter"] = pf_dict
        if transformer_result is not None:
            tf_dict = _available_dict(transformer_result)
            if tf_dict:
                tf_dict.pop("attention_weights", None)
                tf_dict.pop("train_loss_history", None)
            profile["extended_models"]["transformer"] = tf_dict

        # OHLC predictions
        if ohlc_result is not None and ohlc_result.fitted:
            try:
                from operator1.models.ohlc_predictor import format_ohlc_for_profile

                profile["ohlc_predictions"] = format_ohlc_for_profile(ohlc_result)
            except Exception as exc:
                logger.warning("OHLC profile formatting failed: %s", exc)

        # Granger causality
        if granger_result is not None and granger_result.fitted:
            profile["extended_models"]["granger_causality"] = {
                "available": True,
                "n_significant_pairs": len(granger_result.significant_pairs),
                "network_density": granger_result.network_density,
                "n_retained": len(granger_result.retained_variables),
                "n_pruned": len(granger_result.pruned_variables),
                "top_pairs": granger_result.significant_pairs[:10],
            }

        # Time-varying Granger causality (Proposal 3.5)
        if _tv_granger_result is not None and _tv_granger_result.get("n_windows", 0) > 0:
            profile["extended_models"]["time_varying_granger"] = {
                "available": True,
                "n_windows": _tv_granger_result["n_windows"],
                "emerging_pairs": _tv_granger_result.get("emerging_pairs", []),
                "disappearing_pairs": _tv_granger_result.get("disappearing_pairs", []),
            }

        # Multivariate Monte Carlo (Proposal 3.3)
        if _mv_mc_result is not None and _mv_mc_result.get("available"):
            profile["extended_models"]["multivariate_monte_carlo"] = _mv_mc_result

        # Predicted regime shifts (Section E.5 from core idea)
        if regime_shift_result is not None and regime_shift_result.available:
            profile["predicted_regime_shifts"] = regime_shift_result.to_dict()
        else:
            profile["predicted_regime_shifts"] = {"available": False}

        # Dual regimes
        if dual_regime_result is not None and dual_regime_result.fitted:
            profile["extended_models"]["dual_regimes"] = {
                "available": True,
                "fundamental_regime_current": (
                    str(dual_regime_result.fund_regime_labels.iloc[-1])
                    if dual_regime_result.fund_regime_labels is not None
                    and len(dual_regime_result.fund_regime_labels) > 0
                    else None
                ),
                "fundamental_distribution": (
                    dual_regime_result.fund_regime_labels.value_counts(normalize=True)
                    .round(4)
                    .to_dict()
                    if dual_regime_result.fund_regime_labels is not None
                    else {}
                ),
            }

        # Walk-forward results
        if walk_forward_result is not None:
            profile["extended_models"]["walk_forward"] = {
                "available": True,
                "overall_mae": getattr(walk_forward_result, "overall_mae", None),
                "overall_best_model": getattr(walk_forward_result, "overall_best_model", None),
                "n_retrains": len(getattr(walk_forward_result, "retrain_dates", [])),
                "mode_scores": getattr(walk_forward_result, "mode_scores", {}),
                "best_model_by_mode": getattr(walk_forward_result, "best_model_by_mode", {}),
            }

        # Burn-out results
        if burnout_result is not None:
            profile["extended_models"]["burnout"] = {
                "available": True,
                "iterations_completed": burnout_result.iterations_completed,
                "converged": burnout_result.converged,
                "calibrated": getattr(burnout_result, "calibrated", False),
                "weight_stability": getattr(burnout_result, "weight_stability", None),
                "calibration_steps": getattr(burnout_result, "calibration_steps", 0),
                "regime_weights": getattr(burnout_result, "regime_weights", {}),
                "regime_distributions": getattr(burnout_result, "regime_distributions", {}),
            }

        # GA optimization
        if ga_result is not None and ga_result.fitted:
            profile["extended_models"]["genetic_optimizer"] = {
                "available": True,
                "best_weights": ga_result.best_weights,
                "tier_weights": ga_result.tier_weights,
                "n_generations": ga_result.n_generations,
                "converged": ga_result.converged,
            }

        # Recursive day-by-day predictions
        if recursive_result is not None and getattr(recursive_result, "available", False):
            try:
                profile["extended_models"]["recursive_predictions"] = recursive_result.to_dict()
            except Exception:
                profile["extended_models"]["recursive_predictions"] = {"available": True}

        # Synergy metadata
        # Module contribution scores (Section F.1 Category 7 from core idea)
        if (
            pred_result is not None
            and hasattr(pred_result, "module_contributions")
            and pred_result.module_contributions
        ):
            profile.setdefault("model_metrics", {})["module_contributions"] = (
                pred_result.module_contributions
            )

        # Inject feature selection results
        if feature_selection_result is not None and feature_selection_result.fitted:
            profile["feature_selection"] = {
                "available": True,
                "n_input": feature_selection_result.n_input,
                "n_output": feature_selection_result.n_output,
                "boruta_confirmed": feature_selection_result.boruta_confirmed[:20],
                "boruta_tentative": feature_selection_result.boruta_tentative[:10],
                "regime_selected": {
                    k: v[:10] for k, v in feature_selection_result.regime_selected.items()
                },
                "mrmr_selected": feature_selection_result.mrmr_selected[:15],
                "method_contributions": feature_selection_result.method_contributions,
            }
        else:
            profile["feature_selection"] = {"available": False}

        if _synergy_meta:
            profile["synergies_applied"] = {
                "cycle_features_added": _synergy_meta.get("cycle_features_added", []),
                "unified_causal_network": {
                    "n_pairs": len(
                        _synergy_meta.get("unified_causal_network", {}).get("all_pairs", [])
                    ),
                    "n_retained": len(
                        _synergy_meta.get("unified_causal_network", {}).get(
                            "retained_variables", []
                        )
                    ),
                    "density": _synergy_meta.get("unified_causal_network", {}).get(
                        "network_density", 0
                    ),
                },
                "variables_after_pruning": _synergy_meta.get("variables_after_pruning", 0),
                "adjusted_survival_thresholds": _synergy_meta.get(
                    "adjusted_survival_thresholds", {}
                ),
                "pattern_drift_applied": _pattern_drift if not args.skip_models else 1.0,
            }

        # Inject Unified Survival System data into profile
        if survival_controller is not None:
            # Record whether the triage was actually enforced this run, before
            # building the profile dict. A frozen classification that nothing acted
            # on is a different fact from variables being carried forward, and
            # before F09 the report showed only the former -- which read as if the
            # variables had been skipped. The logic lives on the controller so it
            # is unit-testable rather than inline here.
            survival_controller.apply_enforcement_outcome(
                getattr(_ps, "forecast_result", None),
            )
            profile["unified_survival_system"] = survival_controller.to_profile_dict()
        else:
            profile["unified_survival_system"] = {"available": False}

        # Inject model diagnostics (expected path vs actual path)
        if model_diagnostics_result is not None and model_diagnostics_result.available:
            profile["model_diagnostics"] = model_diagnostics_result.to_dict()
        else:
            profile["model_diagnostics"] = {"available": False}

        # Inject scenario engine results
        if scenario_result is not None and scenario_result.available:
            profile["scenario_analysis"] = scenario_result.to_dict()
        else:
            profile["scenario_analysis"] = {"available": False}

        # Reverse stress test (Basel III): minimum shock to trigger survival
        try:
            from operator1.analysis.scenario_engine import compute_reverse_stress_test

            _reverse = compute_reverse_stress_test(cache)
            if _reverse.available:
                profile.setdefault("scenario_analysis", {})["reverse_stress"] = {
                    "revenue_shock_pct": _reverse.revenue_shock_pct,
                    "margin_shock_pp": _reverse.margin_shock_pp,
                    "rate_shock_bps": _reverse.rate_shock_bps,
                    "triggered_variable": _reverse.triggered_variable,
                    "available": True,
                }
        except Exception as _rs_exc:
            logger.debug("Reverse stress test skipped: %s", _rs_exc)

        # Inject multi-frequency fusion results
        if (
            multi_frequency_result is not None
            and hasattr(multi_frequency_result, "available")
            and multi_frequency_result.available
        ):
            profile["multi_frequency"] = multi_frequency_result.to_profile_dict()
        else:
            profile["multi_frequency"] = {"available": False}

        # Inject Signal IC results
        if signal_ic_result is not None and signal_ic_result.available:
            profile["signal_ic"] = signal_ic_result.to_profile_dict()
        else:
            profile["signal_ic"] = {"available": False}

        # Inject prediction log summary (from previous runs)
        if prediction_log_summary is not None:
            profile["prediction_log"] = prediction_log_summary
        else:
            profile["prediction_log"] = {"n_filled": 0, "total_predictions": 0}

        # Compute position signal (-1 to +1 directional conviction)
        _position_signal = 0.0
        try:
            # Base: return_5d forecast direction + magnitude
            _return_forecast = 0.0
            if pred_result is not None and hasattr(pred_result, "predictions"):
                _r5d = pred_result.predictions.get("return_5d", {}).get("5d")
                if _r5d is None:
                    _r5d = pred_result.predictions.get("close", {}).get("5d")
                if _r5d is not None:
                    pf = getattr(_r5d, "point_forecast", None)
                    if pf is not None:
                        _return_forecast = float(pf)

            # IC confidence multiplier
            _ic_conf = 1.0
            if signal_ic_result and signal_ic_result.available:
                _ic_conf = min(2.0, max(0.5, abs(signal_ic_result.best_ic) * 20))

            # Survival regime multiplier
            _surv_mult = 1.0
            if survival_controller is not None:
                if survival_controller.is_survival:
                    _surv_mult = 0.3  # dampen during distress
                # Recovery boost
                _recovery = survival_controller.detect_recovery_signal()
                if _recovery.get("active"):
                    _surv_mult *= _recovery.get("position_signal_boost", 1.0)

            # Combine: forecast * IC confidence * survival multiplier
            _raw_signal = _return_forecast * _ic_conf * _surv_mult
            _position_signal = max(-1.0, min(1.0, _raw_signal * 100))  # scale to -1/+1

            # Label
            if _position_signal > 0.3:
                _pos_label = "buy"
            elif _position_signal < -0.3:
                _pos_label = "sell"
            else:
                _pos_label = "hold"

            profile["position_signal"] = {
                "available": True,
                "signal": round(_position_signal, 4),
                "label": _pos_label,
                "return_forecast": round(_return_forecast, 6),
                "ic_confidence": round(_ic_conf, 4),
                "survival_multiplier": round(_surv_mult, 4),
                "recovery_active": _recovery.get("active", False) if survival_controller else False,
            }
        except Exception as _ps_exc:
            logger.debug("Position signal computation failed: %s", _ps_exc)
            profile["position_signal"] = {"available": False}

        # W2: Inject Hedge Fund Analysis results into profile
        if hf_result is not None and hf_result.available:
            profile["hedge_fund"] = hf_result.to_profile_dict()
        else:
            profile["hedge_fund"] = {"available": False}

        # Save profile -- sanitize dict keys (some model results use tuple keys)
        def _sanitize_keys(obj):
            """Recursively convert non-string dict keys to strings for JSON."""
            if isinstance(obj, dict):
                return {str(k): _sanitize_keys(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_sanitize_keys(i) for i in obj]
            return obj

        profile = _sanitize_keys(profile)
        profile_path = Path(args.output_dir) / "company_profile.json"
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        with open(profile_path, "w", encoding="utf-8") as fh:
            json.dump(profile, fh, indent=2, default=str)
        logger.info("Profile saved: %s", profile_path)

        # Store predictions to log for future IC evaluation
        if pred_result is not None and hasattr(pred_result, "predictions"):
            try:
                from operator1.analysis.prediction_log import store_predictions

                _model_used = {}
                if forecast_result is not None and hasattr(forecast_result, "model_used"):
                    _model_used = forecast_result.model_used
                _surv_regime = "normal"
                if "survival_regime" in cache.columns:
                    _sr = cache["survival_regime"].dropna()
                    if len(_sr) > 0:
                        _surv_regime = str(_sr.iloc[-1])
                store_predictions(
                    ticker=ticker,
                    predictions=pred_result.predictions,
                    model_used=_model_used,
                    survival_regime=_surv_regime,
                    run_date=_backtest_end_date,
                    cache=cache,
                )
            except Exception as _pl_exc:
                logger.debug("Prediction log storage failed: %s", _pl_exc)

        # Append to the durable prediction ledger.
        #
        # `store_predictions` above writes a per-run summary that is overwritten
        # next run; the ledger is append-only, which is what makes accuracy
        # measurable across runs. Strictly additive: nothing in the pipeline
        # reads the ledger, and a ledger failure must never fail the run.
        if pred_result is not None and hasattr(pred_result, "predictions"):
            try:
                from operator1.monitoring.prediction_ledger import (
                    LEDGER_PATH,
                    append_predictions,
                    build_records,
                )

                _ledger_model_used = {}
                if forecast_result is not None and hasattr(forecast_result, "model_used"):
                    _ledger_model_used = forecast_result.model_used

                _ledger_as_of = (
                    str(_backtest_end_date) if _backtest_end_date else date.today().isoformat()
                )
                _ledger_records = build_records(
                    run_id=f"{market_info.market_id}:{ticker}:{_ledger_as_of}",
                    market_id=market_info.market_id,
                    company=ticker,
                    as_of=_ledger_as_of,
                    predictions=pred_result.predictions,
                    model_used=_ledger_model_used,
                    cache=cache,
                    n_rows=len(cache) if cache is not None else 0,
                )
                _ledger_added = append_predictions(
                    _ledger_records,
                    Path(args.output_dir) / LEDGER_PATH.name,
                )
                logger.info("Prediction ledger: %d new record(s)", _ledger_added)
            except Exception as _ledger_exc:
                logger.warning("Prediction ledger append skipped: %s", _ledger_exc)

        # Validate profile completeness before report generation
        try:
            from operator1.report.profile_schema import validate_profile

            _profile_issues = validate_profile(profile)
            if _profile_issues:
                logger.warning(
                    "Profile validation: %d issues (report may have missing sections)",
                    len(_profile_issues),
                )
        except Exception as exc:
            logger.debug("Profile validation skipped: %s", exc)

    except Exception as exc:
        logger.error("Profile building failed: %s", exc)
        return 1

    # ------------------------------------------------------------------
    # Step 8: Generate report via Gemini (optional)
    # ------------------------------------------------------------------
    if not args.skip_report:
        logger.info("")
        logger.info("Step 8: Generating reports (Basic + Pro + Premium)...")

        from operator1.report.report_generator import generate_all_reports

        try:
            all_reports = generate_all_reports(
                profile=profile,
                llm_client=llm_client,
                cache=cache,
                output_dir=Path(args.output_dir) / "report",
                generate_pdf=args.pdf,
            )
            for tier_name, report_output in all_reports.items():
                # A tier must return a dict. If it does not, say which tier and
                # what came back instead, rather than letting the real error
                # surface later as the uninformative "'bool' object has no
                # attribute 'get'" seen on a live Kaggle run.
                if not isinstance(report_output, dict):
                    logger.warning(
                        "  %s report: unexpected result type %s (expected dict)",
                        tier_name.capitalize(),
                        type(report_output).__name__,
                    )
                    continue
                logger.info(
                    "  %s report: %s",
                    tier_name.capitalize(),
                    report_output.get("markdown_path"),
                )
            premium = all_reports.get("premium") or {}
            if isinstance(premium, dict) and premium.get("pdf_path"):
                logger.info("PDF saved: %s", premium["pdf_path"])
        except Exception as exc:
            # Log where it happened, not just what. The message alone
            # ("'bool' object has no attribute 'get'") does not identify the
            # line, and this path is predominantly exercised on Kaggle where the
            # surrounding log is all you get back. exc_info puts the traceback in
            # the run log, which is streamed to the dashboard.
            logger.error(
                "Report generation failed: %s: %s (see traceback below)",
                type(exc).__name__,
                exc,
            )
            logger.error("Report generation traceback", exc_info=True)

        # Step 8-USS: Generate triage card when in company distress
        # Only for company_survival and extreme_survival (not modified_survival,
        # where the company itself is healthy but country is in crisis)
        if survival_controller is not None and survival_controller.current_regime in (
            "company_survival",
            "extreme_survival",
        ):
            try:
                from operator1.report.triage_card import generate_triage_card

                triage_output = generate_triage_card(
                    profile=profile,
                    cache=cache,
                    scenario_result=scenario_result,
                    controller=survival_controller,
                    output_dir=Path(args.output_dir) / "report",
                )
                if triage_output.get("markdown_path"):
                    logger.info("Triage card saved: %s", triage_output["markdown_path"])
            except Exception as exc:
                logger.warning("Triage card generation failed: %s", exc)
    else:
        logger.info("Step 8: Skipped (--skip-report)")

    # ------------------------------------------------------------------
    # Done
    # ------------------------------------------------------------------
    logger.info("")
    logger.info("=" * 60)
    logger.info("PIPELINE COMPLETE")
    logger.info("=" * 60)
    logger.info("Market: %s (%s)", market_info.country, market_info.pit_api_name)
    logger.info("Company: %s (%s)", company_name, ticker)
    logger.info("Output directory: %s", args.output_dir)

    return 0


def _run_scoring(*, report_only: bool, as_of: str | None, output_dir: str = "cache") -> int:
    """Score due ledger predictions and print accuracy metrics.

    This is the second half of the prediction loop. ``append_predictions``
    records what the pipeline forecast; this fills in what actually happened,
    several days later, and reports how accurate the forecasts were.

    Parameters
    ----------
    report_only:
        Skip the outcome fetch and only print metrics from what is already
        scored. Offline-safe.
    as_of:
        Treat this ISO date as today when deciding which predictions are due.
    output_dir:
        Directory holding ``prediction_ledger.jsonl``. Defaults to ``cache``,
        matching the pipeline's own output directory.
    """
    from operator1.logging_setup import setup_logging
    from operator1.monitoring import prediction_ledger as pl
    from operator1.monitoring import score_runs as sr

    # This runs at module scope before argparse, so main's default console
    # format is already installed. The scoring commands have always used the
    # compact format (no timestamp), so re-apply it here rather than letting the
    # format depend on which entry point happened to win.
    setup_logging(style="compact", force=True)

    ledger_path = Path(output_dir) / pl.LEDGER_PATH.name

    if not ledger_path.exists():
        logger.error(
            "No prediction ledger found at %s. Run the pipeline (or a backtest) "
            "first so there are predictions to score.",
            ledger_path,
        )
        return 1

    if report_only:
        report = sr.write_report(ledger_path)
    else:
        counts = sr.score_due(ledger_path, as_of=as_of)
        logger.info(
            "Scoring: %d due, %d scored, %d pending, %d gave up",
            counts["due"],
            counts["scored"],
            counts["pending"],
            counts["gave_up"],
        )
        report = sr.write_report(ledger_path)

    # Print the human-readable view to stdout so the result is visible without
    # opening cache/prediction_metrics.md.
    print()
    print(pl.render_report_markdown(report))
    return 0


def _generate_report_only(args: argparse.Namespace, secrets: dict) -> int:
    """Generate report from an existing profile JSON."""
    profile_path = Path(args.output_dir) / "company_profile.json"
    if not profile_path.exists():
        logger.error("No existing profile found at %s. Run full pipeline first.", profile_path)
        return 1

    with open(profile_path, encoding="utf-8") as fh:
        profile = json.load(fh)

    from operator1.clients.llm_factory import create_llm_client

    llm_client = create_llm_client(secrets)

    from operator1.report.report_generator import generate_report

    report_output = generate_report(
        profile=profile,
        llm_client=llm_client,
        output_dir=Path(args.output_dir) / "report",
        generate_pdf=args.pdf,
    )
    logger.info("Report saved: %s", report_output.get("markdown_path"))
    return 0


def _report_run_outcome(
    exit_code: int,
    exit_message: str,
    started_at: str,
    out_dir: Path | str | None = None,
    step_health: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Post-run reporting, ported from Qlib's record shape.

    The run declares its artifacts and the completion event carries the inventory (see
    ``operator1/report/run_manifest.py``).

    Extracted from the ``__main__`` block so a test can **execute** it: asserting substrings in
    ``main.py``'s source proves a string exists, not that the path runs -- the audit skill's
    "an artifact test is not a generator test".

    Called on BOTH paths on purpose. A partial run is exactly when a reader most needs to know what
    was produced before it stopped, and previously ``run_done`` carried only ``message="exit 0"``
    -- no counts, no per-stage timing, none of the 27 artifacts.

    step_health:
        The pipeline spine's monitor summary (``StepRun.as_dict()``), or ``None``. Carried into
        the manifest so the report can answer "which steps failed / degraded" — measured before
        this existed, `failed_steps`, `degraded_steps` and `monitoring.step_monitor` had **0**
        references anywhere in `operator1/report/` or `operator1/stages/`, i.e. the spine
        recorded and nothing read it.

    Returns the summary dict, empty when reporting itself failed (which must never mask the
    original exit reason).
    """
    run_summary: dict[str, Any] = {}
    try:
        from operator1.constants import CACHE_DIR
        from operator1.monitoring.stage_events import read_events
        from operator1.report.run_manifest import (
            build_run_manifest,
            build_run_summary,
            render_run_summary_markdown,
        )

        # `args` is local to main(), so it is not in scope here. The pipeline's own default is
        # the CACHE_DIR constant, which is what --output-dir overrides.
        target = Path(out_dir) if out_dir is not None else Path(CACHE_DIR)
        manifest = build_run_manifest(target)
        if step_health:
            # Attached AFTER the filesystem scan: `build_run_manifest` is deliberately
            # filesystem-derived, and step health is not a file — it is what the spine saw.
            manifest.step_health = step_health
        try:
            events = read_events(limit=400)
        except Exception:  # telemetry must never break reporting
            events = []
        run_summary = build_run_summary(
            manifest,
            status="done" if (exit_code == 0 and not exit_message) else "failed",
            events=events,
            started_at=started_at,
        )
        summary_path = target / "run_summary.md"
        summary_path.write_text(render_run_summary_markdown(run_summary), encoding="utf-8")
        logger.info("%s", manifest.step_health_summary())
        logger.info(
            "Run summary: %d artifact(s) produced, %d missing (%d required); %s",
            run_summary["artifacts"]["n_produced"],
            run_summary["artifacts"]["n_missing"],
            run_summary["artifacts"]["n_missing_required"],
            summary_path,
        )
    except Exception as summary_exc:  # never mask the original exit reason
        logger.warning("Post-run summary failed: %s", summary_exc)

    artifacts = (run_summary.get("artifacts") or {}) if run_summary else {}
    if exit_code == 0 and not exit_message:
        _emit_telemetry(
            "run_done",
            message="exit 0",
            n_artifacts=artifacts.get("n_produced"),
            artifacts_missing=artifacts.get("n_missing"),
            artifacts_missing_required=artifacts.get("n_missing_required"),
            stage_count=run_summary.get("n_stages_completed"),
            stage_elapsed_s=run_summary.get("stage_elapsed_s"),
        )
    else:
        _emit_telemetry(
            "run_failed",
            message=exit_message or f"exit {exit_code}",
            n_artifacts=artifacts.get("n_produced"),
            artifacts_missing=artifacts.get("n_missing"),
        )
    _finalize_log()
    return run_summary


if __name__ == "__main__":
    _exit_code = 1
    _exit_message = ""
    _run_started_at = datetime.now(UTC).isoformat()
    try:
        _exit_code = main()
    except SystemExit as _exc:
        _exit_code = int(_exc.code or 0)
        raise
    except BaseException as _exc:
        _exit_message = f"{type(_exc).__name__}: {_exc}"
        # R129: the `raise` below sends the traceback to STDERR, but the durable artifact
        # (`cache/pipeline_run.md`, the file `_finalize_log` tells the user "Log saved to")
        # recorded only `ValueError: boom` -- no stack. Two reasons, both measured:
        # (1) the exception is re-raised, so Python's excepthook prints the traceback outside
        #     the logging system; and (2) `_finalize_log()` runs in the `finally`, which
        #     closes the markdown fence BEFORE the exception leaves this frame, so even
        #     `install_traceback_hook` (which fires at interpreter exit) would append its
        #     record after the closed fence. Logging here is the only placement that puts
        #     the stack inside the fenced block, which is what makes the log readable.
        logger.error("Uncaught exception -- pipeline aborted", exc_info=_exc)
        raise
    finally:
        # Publish the step health the 17 hand-written sites recorded during the run. Before this
        # argument existed the reporter accepted `step_health` and rendered a `## Step health`
        # section, but nothing ever produced a value, so every real run printed "Not recorded"
        # (R34). `finish()` closes the timing window so `elapsed` covers the whole pass.
        if _STEP_SITES is not None:
            _STEP_SITES.finish()
        _report_run_outcome(
            _exit_code,
            _exit_message,
            _run_started_at,
            step_health=_STEP_SITES.as_dict() if _STEP_SITES is not None else None,
        )
    sys.exit(_exit_code)
