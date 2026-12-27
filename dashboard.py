#!/usr/bin/env python3
"""Operator 1 -- Desktop Dashboard.

Native desktop application for financial analysis pipeline.
Replaces run.py's linear terminal flow with a professional,
non-linear GUI built with NiceGUI.

Usage:
    python dashboard.py
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import os
import sys
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as dist_version
from pathlib import Path
from typing import Any

from nicegui import app, ui

from operator1.monitoring import run_control as rc

# The dashboard uses repo-relative paths everywhere (``cache/...``).  Pin
# the working directory to the checkout so launching it from another folder
# still reads the same telemetry the pipeline writes.
os.chdir(Path(__file__).resolve().parent)

logger = logging.getLogger(__name__)

# Static directories registered so far.  The dashboard may start before any
# run has produced a report, so these cannot be registered at import time;
# they are mounted on first use.  NiceGUI 4 allows adding a route while a
# page is being built, but re-adding it on every visit would grow the router.
_STATIC_MOUNTS: set[tuple[str, str]] = set()


def _mount_static(url_path: str, directory: Path) -> bool:
    """Serve *directory* under *url_path* once; return whether it is mounted."""
    key = (url_path, str(directory))
    if key in _STATIC_MOUNTS:
        return True
    if not directory.exists():
        return False
    try:
        app.add_static_files(url_path, str(directory))
    except Exception:
        logger.warning("Could not serve %s from %s", url_path, directory, exc_info=True)
        return False
    _STATIC_MOUNTS.add(key)
    return True


# ---------------------------------------------------------------------------
# State management
# ---------------------------------------------------------------------------

_STATE_FILE = Path("cache/dashboard_state.json")
_HISTORY_FILE = Path("cache/analysis_history.json")


class DashboardState:
    """Persistent dashboard state."""

    def __init__(self) -> None:
        self.llm_provider: str = ""
        self.llm_model: str = ""
        self.region: str = ""
        self.market_id: str = ""
        self.company: str = ""
        self.skip_linked: bool = False
        self.skip_models: bool = False
        self.gen_pdf: bool = False
        self.data_mode: str = "wrappers"
        # Where the pipeline executes. "local" runs main.py here; "github" dispatches a
        # GitHub Actions run of the same workflow CI uses. Defaults to github because
        # that is the path with working, free, verified execution.
        #
        # "kaggle" is intentionally NOT a selectable mode any more: its kernel queue
        # never dispatched this suite (upstream issue Kaggle/kaggle-cli#1169, still
        # open). The kaggle_mode flag and the runner code are kept because the
        # model-probe paths do work; nothing selects them from the UI.
        self.execution_mode: str = "github"
        self.kaggle_mode: bool = False
        self.github_mode: bool = True
        self.keys: dict[str, str] = {}
        self.dep_status: dict[str, bool] = {}
        self.dep_versions: dict[str, str] = {}
        self.history: list[dict] = []
        self._load()

    def _load(self) -> None:
        if _STATE_FILE.exists():
            try:
                data = json.loads(_STATE_FILE.read_text())
                for k, v in data.items():
                    if hasattr(self, k):
                        setattr(self, k, v)
            except Exception as exc:
                logger.debug("Run-state file unreadable; keeping defaults (optional): %s", exc)
        if _HISTORY_FILE.exists():
            try:
                self.history = json.loads(_HISTORY_FILE.read_text())
            except Exception:
                self.history = []

    def save(self) -> None:
        _STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "llm_provider": self.llm_provider,
            "llm_model": self.llm_model,
            "region": self.region,
            "market_id": self.market_id,
            "company": self.company,
            "skip_linked": self.skip_linked,
            "skip_models": self.skip_models,
            "gen_pdf": self.gen_pdf,
            "data_mode": self.data_mode,
            # execution_mode is the single source of truth for where a run goes.
            # kaggle_mode/github_mode were previously either unsaved (kaggle) or
            # nonexistent (github), so a toggle silently reset to its default on
            # every reload.
            "execution_mode": self.execution_mode,
            "kaggle_mode": self.kaggle_mode,
            "github_mode": self.github_mode,
        }
        _STATE_FILE.write_text(json.dumps(data, indent=2))

    def add_history(self, entry: dict) -> None:
        self.history.insert(0, entry)
        self.history = self.history[:50]
        _HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _HISTORY_FILE.write_text(json.dumps(self.history, indent=2, default=str))


state = DashboardState()


# ---------------------------------------------------------------------------
# Global config helpers (read/write global_config.yml from dashboard)
# ---------------------------------------------------------------------------


def _get_config_value(key: str, subkey: str | None = None, default: str = "") -> str:
    """Read a value from global_config.yml."""
    try:
        from operator1.config_loader import get_global_config

        cfg = get_global_config()
        if subkey:
            return str(cfg.get(key, {}).get(subkey, default))
        return str(cfg.get(key, default))
    except Exception:
        return default


def _set_config_value(key: str, subkey: str | None, value: str) -> None:
    """Write a value to global_config.yml and invalidate cache."""
    try:
        import yaml

        config_path = Path("config/global_config.yml")
        with open(config_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        if subkey:
            if key not in cfg or not isinstance(cfg[key], dict):
                cfg[key] = {}
            cfg[key][subkey] = value
        else:
            cfg[key] = value
        with open(config_path, "w", encoding="utf-8") as f:
            yaml.dump(cfg, f, default_flow_style=False, sort_keys=False, allow_unicode=True)
        # Invalidate config cache so next pipeline run picks up new value
        from operator1.config_loader import _cache

        _cache.pop("global_config", None)
    except Exception as exc:
        logging.getLogger(__name__).warning("Failed to save config: %s", exc)


# ---------------------------------------------------------------------------
# Dependency checking
# ---------------------------------------------------------------------------

DEPENDENCY_STAGES = {
    "Stage 1 (Core)": [
        ("numpy", "numpy"),
        ("pandas", "pandas"),
        ("pyarrow", "pyarrow"),
        ("scipy", "scipy"),
        ("requests", "requests"),
        ("yaml", "pyyaml"),
        ("matplotlib", "matplotlib"),
        ("pytest", "pytest"),
    ],
    "Stage 2 (ML)": [
        ("sklearn", "scikit-learn"),
        ("statsmodels", "statsmodels"),
        ("xgboost", "xgboost"),
        ("ruptures", "ruptures"),
        ("hmmlearn", "hmmlearn"),
        ("arch", "arch"),
        ("shap", "shap"),
        ("mapie", "mapie"),
    ],
    "Stage 3 (Deep Learning)": [
        ("torch", "torch"),
        ("arviz", "arviz"),
        ("pymc", "pymc"),
    ],
    "Stage 4 (Wrappers)": [
        ("edgar", "edgartools"),
        ("yfinance", "yfinance"),
        ("wbgapi", "wbgapi"),
        ("fredapi", "fredapi"),
        ("dart_fss", "dart-fss"),
        ("pykrx", "pykrx"),
    ],
}


def check_dependencies() -> tuple[dict[str, bool], dict[str, str], float]:
    """Check all dependencies, return (status, versions, progress)."""
    total = sum(len(pkgs) for pkgs in DEPENDENCY_STAGES.values())
    checked = 0
    dep_status: dict[str, bool] = {}
    dep_versions: dict[str, str] = {}

    for packages in DEPENDENCY_STAGES.values():
        for import_name, pip_name in packages:
            try:
                mod = __import__(import_name)
                dep_status[pip_name] = True
                dep_versions[pip_name] = getattr(mod, "__version__", "OK")
            except ImportError:
                dep_status[pip_name] = False
                dep_versions[pip_name] = "missing"
            checked += 1

    return dep_status, dep_versions, checked / total


# ---------------------------------------------------------------------------
# Env key loading
# ---------------------------------------------------------------------------


def load_env_keys() -> dict[str, str]:
    """Load API keys from .env and environment."""
    keys: dict[str, str] = {}
    env_path = Path(".env")
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and v and not v.startswith("your_"):
                keys[k] = v
    for key_name in [
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENROUTER_API_KEY",
        "EDGAR_IDENTITY",
        "COMPANIES_HOUSE_API_KEY",
        "DART_API_KEY",
        "JQUANTS_API_KEY",
        "FRED_API_KEY",
    ]:
        env_val = os.environ.get(key_name, "")
        if env_val and key_name not in keys:
            keys[key_name] = env_val
    return keys


def mask_key(key: str) -> str:
    if len(key) <= 8:
        return key[:2] + "***" + key[-2:]
    return key[:4] + "***" + key[-4:]


# ---------------------------------------------------------------------------
# Market data helpers
# ---------------------------------------------------------------------------


def get_regions() -> list[str]:
    try:
        from operator1.clients.pit_registry import get_regions as _gr

        return _gr()
    except Exception:
        return ["North America", "Europe", "Asia", "South America"]


def get_markets_for_region(region: str) -> list[dict]:
    try:
        from operator1.clients.pit_registry import get_markets_by_region

        markets = get_markets_by_region(region)
        return [
            {"id": m.market_id, "label": f"{m.country} -- {m.pit_api_name}", "country": m.country}
            for m in markets
        ]
    except Exception:
        return []


def quarter_end_dates(now: datetime | None = None, years: int = 3) -> list[str]:
    """Quarter-end dates that a filing can actually carry, newest first.

    The dashboard's date picker must offer dates a *filing* can have, not arbitrary calendar
    days: financial statements are period-end dated, so every option is a quarter end
    (Mar 31 / Jun 30 / Sep 30 / Dec 31). The newest option is the most recently COMPLETED
    quarter -- the quarter we are inside has not been filed yet, so offering it would invite a
    date no data can exist for.

    The quarter-end convention is shared with `clients/filing_discoverer.py`, which maps a
    period like "4-2025" to `2025-12-31` using the same four dates; this function is the single
    place the *list* is built so the two cannot drift.

    Parameters
    ----------
    now:
        Reference instant, defaults to `datetime.now(UTC)`. Injectable so the output is
        testable without freezing the clock.
    years:
        How many years of history to offer (default 3 = 12 quarters).

    Returns
    -------
    Date strings in ISO form, newest first. Always non-empty.
    """
    ref = now or datetime.now(UTC)
    # The most recent COMPLETED quarter end. `(ref.month - 1) // 3` counts completed quarters in
    # the current year (0..3); subtracting 1 steps back to the last finished one, which is why
    # January maps to December of the previous year.
    completed_index = (ref.month - 1) // 3 - 1
    year = ref.year
    if completed_index < 0:
        completed_index = 3  # Q4 of the previous year
        year -= 1

    out: list[str] = []
    for _ in range(years * 4):
        quarter = completed_index + 1  # 1..4
        month = quarter * 3
        # Every quarter end is a 31st except Jun 30 and Sep 30, so the mapping is a constant --
        # simpler and faster than a calendar lookup, and it cannot disagree with the convention
        # `clients/filing_discoverer.py` already uses.
        from operator1.freq_constants import QUARTER_END_DAYS as _qe

        last_day = next(d for (m, d) in _qe.values() if m == month)
        out.append(f"{year:04d}-{month:02d}-{last_day:02d}")
        completed_index -= 1
        if completed_index < 0:
            completed_index = 3
            year -= 1
    return out


def get_llm_providers(keys: dict) -> list[dict]:
    providers = []
    if keys.get("GEMINI_API_KEY"):
        providers.append({"id": "gemini", "name": "Google Gemini", "active": True})
    if keys.get("ANTHROPIC_API_KEY"):
        providers.append({"id": "claude", "name": "Anthropic Claude", "active": True})
    if keys.get("OPENROUTER_API_KEY"):
        providers.append({"id": "openrouter", "name": "OpenRouter", "active": True})
    if not providers:
        providers.append({"id": "", "name": "No LLM keys configured", "active": False})
    return providers


# ---------------------------------------------------------------------------
# UI: Splash screen
# ---------------------------------------------------------------------------


def create_splash(on_complete):
    """Create splash screen with dependency loading bar."""
    with ui.column().classes("w-full h-screen items-center justify-center bg-monokai-base"):
        ui.label("OPERATOR 1").classes("text-4xl font-bold text-white mb-2")
        ui.label("Point-in-Time Financial Analysis").classes("text-lg text-gray-400 mb-1")
        ui.label("25 markets | $95T+ coverage | 25+ models").classes("text-sm text-gray-500 mb-8")

        progress = ui.linear_progress(value=0, show_value=False).classes("w-96")
        progress_label = ui.label("Initializing...").classes("text-gray-400 mt-2")
        stage_labels: dict[str, ui.label] = {}

        with ui.column().classes("mt-4 w-96"):
            for stage_name in DEPENDENCY_STAGES:
                stage_labels[stage_name] = ui.label(f"  {stage_name}").classes(
                    "text-sm text-gray-600"
                )

    async def run_checks():
        total = sum(len(pkgs) for pkgs in DEPENDENCY_STAGES.values()) + 2
        checked = 0

        # Python + internet
        progress_label.text = "Checking Python version..."
        checked += 1
        progress.value = checked / total
        await asyncio.sleep(0.1)

        progress_label.text = "Checking internet..."
        checked += 1
        progress.value = checked / total
        await asyncio.sleep(0.1)

        # Each stage
        for stage_name, packages in DEPENDENCY_STAGES.items():
            stage_labels[stage_name].classes(replace="text-sm monokai-purple")
            for import_name, pip_name in packages:
                progress_label.text = f"Loading {pip_name}..."
                # Locate the module and read the installed version instead of
                # importing it.  Importing torch/pymc just to print a version
                # took tens of seconds on a weak laptop and kept gigabytes in
                # the dashboard process for its whole lifetime.
                try:
                    installed = importlib.util.find_spec(import_name) is not None
                except Exception:
                    installed = False
                if installed:
                    try:
                        version_text = dist_version(pip_name)
                    except PackageNotFoundError:
                        version_text = "OK"
                    except Exception:
                        version_text = "OK"
                    state.dep_status[pip_name] = True
                    state.dep_versions[pip_name] = version_text
                else:
                    state.dep_status[pip_name] = False
                    state.dep_versions[pip_name] = "missing"
                checked += 1
                progress.value = checked / total
                await asyncio.sleep(0.05)

            all_ok = all(state.dep_status.get(p, False) for _, p in packages)
            if all_ok:
                stage_labels[stage_name].classes(replace="text-sm text-green-400")
                stage_labels[stage_name].text = f"  {stage_name} -- done"
            else:
                stage_labels[stage_name].classes(replace="text-sm text-red-400")
                missing = [p for _, p in packages if not state.dep_status.get(p, False)]
                stage_labels[stage_name].text = f"  {stage_name} -- missing: {', '.join(missing)}"

        # Load keys
        progress_label.text = "Loading API keys..."
        state.keys = load_env_keys()
        progress.value = 1.0
        progress_label.text = "Ready!"
        await asyncio.sleep(0.5)

        on_complete()

    ui.timer(0.5, run_checks, once=True)


# ---------------------------------------------------------------------------
# UI: Main layout
# ---------------------------------------------------------------------------


def create_main_layout():
    """Create the main dashboard with browser-style top tab navigation."""

    # Header bar with branding + connection indicator
    with ui.header().classes("bg-monokai-card text-white items-center justify-between"):
        with ui.row().classes("items-center gap-3"):
            ui.label("OPERATOR 1").classes("text-xl font-bold")
            # Connection status dot (green = online, red = offline)
            conn_dot = ui.html(
                '<span id="conn-dot" style="display:inline-block;width:10px;height:10px;'
                'border-radius:50%;background:#666;margin-left:4px;" title="Checking..."></span>'
            )
            conn_label = ui.label("").classes("text-xs text-gray-400")
        with ui.row().classes("items-center gap-4"):
            health_badge = ui.badge("--/25 OK", color="gray").classes("text-xs")
            dark = ui.dark_mode(True)
            ui.button(icon="dark_mode", on_click=dark.toggle).props("flat color=white size=sm")

    # Internet connection check (runs async, updates the dot)
    async def _check_connection():
        import socket as _sock

        def _probe():
            # DNS + TCP are blocking; run them off the event loop so an
            # offline machine cannot freeze the whole dashboard for seconds.
            hosts = [("data.sec.gov", 443), ("api.stlouisfed.org", 443), ("1.1.1.1", 53)]
            for host, port in hosts:
                try:
                    import time as _t

                    t0 = _t.time()
                    s = _sock.create_connection((host, port), timeout=3)
                    elapsed = int((_t.time() - t0) * 1000)
                    s.close()
                    return elapsed
                except Exception:
                    # INTENTIONAL: tries three probe hosts in turn; a blocked/offline host falls
                    # through so the next one can answer, and the caller handles an all-hosts failure
                    # as latency_ms=None.
                    continue
            return None

        latency_ms = await asyncio.to_thread(_probe)
        if latency_ms is not None:
            conn_dot.set_content(
                '<span id="conn-dot" style="display:inline-block;width:10px;height:10px;'
                'border-radius:50%;background:#00b894;box-shadow:0 0 6px #00b89488;" '
                f'title="Connected ({latency_ms}ms)"></span>'
            )
            conn_label.text = f"{latency_ms}ms"
            conn_label.classes(replace="text-xs monokai-green")
        else:
            conn_dot.set_content(
                '<span id="conn-dot" style="display:inline-block;width:10px;height:10px;'
                'border-radius:50%;background:#e17055;box-shadow:0 0 6px #e1705588;" '
                'title="No connection"></span>'
            )
            conn_label.text = "offline"
            conn_label.classes(replace="text-xs monokai-coral")

    # Check connection on load and every 30 seconds
    ui.timer(0.5, _check_connection, once=True)
    ui.timer(30.0, _check_connection)

    # Load health status into badge
    try:
        health_file = Path("cache/wrapper_health.json")
        if health_file.exists():
            hdata = json.loads(health_file.read_text())
            h = hdata.get("healthy", 0)
            t = hdata.get("total_markets", 25)
            health_badge.text = f"{h}/{t} OK"
            health_badge._props["color"] = "green" if h == t else "orange" if h > t - 3 else "red"
    except Exception as exc:
        logger.debug("Wrapper-health badge unreadable; leaving it unset (optional): %s", exc)

    # Browser-style tab bar (static, non-closable tabs)
    with ui.tabs().classes("w-full bg-monokai-surface") as tabs:
        tab_home = ui.tab("Home", icon="home")
        tab_analyze = ui.tab("New Analysis", icon="search")
        tab_report = ui.tab("Report", icon="description")
        tab_accuracy = ui.tab("Accuracy", icon="insights")
        tab_weights = ui.tab("Scoring Weights", icon="tune")
        tab_health = ui.tab("Health", icon="monitor_heart")
        tab_models = ui.tab("Model Tests", icon="science")
        tab_config = ui.tab("Settings", icon="settings")

    with ui.tab_panels(tabs, value=tab_home).classes("w-full flex-grow"):
        with ui.tab_panel(tab_home).classes("p-6"):
            render_home(tabs=tabs)
        with ui.tab_panel(tab_analyze).classes("p-6"):
            render_analyze()
        with ui.tab_panel(tab_report).classes("p-6"):
            render_report()
        with ui.tab_panel(tab_accuracy).classes("p-6"):
            render_accuracy()
        with ui.tab_panel(tab_weights).classes("p-6"):
            render_scoring_weights()
        with ui.tab_panel(tab_health).classes("p-6"):
            render_health()
        with ui.tab_panel(tab_models).classes("p-6"):
            render_model_tests()
        with ui.tab_panel(tab_config).classes("p-6"):
            render_config()


# ---------------------------------------------------------------------------
# Page: Home
# ---------------------------------------------------------------------------


def render_home(tabs=None):
    """Home page -- last analysis or welcome screen.

    ``tabs`` is the tab bar from `create_main_layout`, passed so the two welcome-screen
    buttons can switch tabs. Both had `on_click=lambda: None` -- vulture flagged the dead
    lambda only via the unused `interactive` argument in main.py, but reading the two
    handlers showed **"Start New Analysis" and "Configure API Keys" did nothing at all**
    (ledger R115). The targets already existed: the `New Analysis` tab and the Settings tab
    whose `render_config()` IS the API-keys screen (verified: it lists GEMINI/ANTHROPIC/
    OPENROUTER/EDGAR/COMPANIES_HOUSE/JQUANTS/DART/FRED).
    """
    _render_live_run_banner()

    # Check for previous analysis
    profile_path = Path("cache/company_profile.json")
    if profile_path.exists():
        try:
            profile = json.loads(profile_path.read_text())
            identity = profile.get("identity", {})
            name = identity.get("name", "Unknown")
            ticker = identity.get("ticker", "")
            country = identity.get("country", "")
            sector = identity.get("sector", "")

            ui.label(f"{name} ({ticker})").classes("text-2xl font-bold")
            ui.label(f"{sector} | {country}").classes("text-gray-400")
            ui.separator()

            # Summary cards
            with ui.row().classes("gap-4 mt-4"):
                survival = profile.get("survival", {})
                mc = profile.get("monte_carlo", {})
                fh = profile.get("financial_health", {})

                _card(
                    "Health Score",
                    f"{fh.get('latest_composite', 'N/A'):.0f}/100"
                    if isinstance(fh.get("latest_composite"), (int, float))
                    else "N/A",
                    fh.get("latest_label", ""),
                    "favorite",
                )
                _card(
                    "Survival Prob",
                    f"{mc.get('survival_probability_mean', 0):.0%}"
                    if mc.get("survival_probability_mean")
                    else "N/A",
                    "",
                    "shield",
                )
                _card("Regime", survival.get("survival_regime", "unknown"), "", "timeline")

            # Position Signal card
            pos = profile.get("position_signal", {})
            if pos.get("available"):
                with ui.row().classes("gap-4 mt-2"):
                    _signal_val = pos.get("signal", 0)
                    _signal_label = pos.get("label", "hold").upper()
                    _signal_color = (
                        "green" if _signal_val > 0.3 else "red" if _signal_val < -0.3 else "orange"
                    )
                    _card(
                        "Position Signal",
                        f"{_signal_val:+.2f} ({_signal_label})",
                        "",
                        "trending_up",
                    )

            # USS + Scenario row
            uss = profile.get("unified_survival_system", {})
            scenario = profile.get("scenario_analysis", {})
            if uss.get("available") or scenario.get("available"):
                ui.separator()
                ui.label("Unified Survival System").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    if uss.get("available"):
                        _uss_regime = uss.get("current_regime", "unknown")
                        _card("USS Regime", _uss_regime.replace("_", " ").title(), "", "shield")
                    if scenario.get("available"):
                        _orderly = scenario.get("orderly", {})
                        _catastrophic = scenario.get("catastrophic", {})
                        _card(
                            "Orderly Surv",
                            f"{_orderly.get('survival_prob_252d', 0):.0%}",
                            "252d",
                            "check_circle",
                        )
                        _card(
                            "Catastrophic",
                            f"{_catastrophic.get('survival_prob_252d', 0):.0%}",
                            "252d",
                            "dangerous",
                        )

            # Predicted regime shifts
            shifts = profile.get("predicted_regime_shifts", {})
            if shifts.get("available"):
                ui.separator()
                ui.label("Regime Shift Prediction").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card("P(Exit 21d)", f"{shifts.get('prob_exit_21d', 0):.0%}", "", "swap_horiz")
                    _card(
                        "P(Exit 252d)", f"{shifts.get('prob_exit_252d', 0):.0%}", "", "swap_horiz"
                    )
                    _card(
                        "Expected Days",
                        f"{shifts.get('expected_days_to_shift', 0):.0f}",
                        f"Next: {shifts.get('most_probable_next_regime', '?')}",
                        "schedule",
                    )

            # Multi-frequency fusion
            mf = profile.get("multi_frequency", {})
            if mf.get("available"):
                _rc = mf.get("regime_consensus", {})
                _sv = mf.get("survival", {})
                ui.separator()
                ui.label("Multi-Frequency Fusion").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card(
                        "Consensus",
                        _rc.get("consensus_regime", "?"),
                        f"{_rc.get('agreement_ratio', 0):.0%} agreement",
                        "merge_type",
                    )
                    _card(
                        "Fused Survival",
                        f"{_sv.get('fused_probability', 0):.0%}",
                        f"Weakest: {_sv.get('weakest_frequency', '?')}",
                        "link",
                    )

            # Product Segments
            ps = profile.get("product_segments", {})
            if ps.get("available"):
                ui.separator()
                ui.label("Product Segments").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card(
                        "Segments",
                        str(ps.get("n_segments", 0)),
                        ps.get("dominant_segment", ""),
                        "category",
                    )
                    _dom_pct = ps.get("dominant_segment_pct", 0)
                    _card(
                        "Dominant Share",
                        f"{_dom_pct:.0%}" if _dom_pct else "N/A",
                        ps.get("source", ""),
                        "pie_chart",
                    )

            # Signal IC
            sig_ic = profile.get("signal_ic", {})
            if sig_ic.get("available"):
                ui.separator()
                ui.label("Signal Quality").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card(
                        "Best Signal",
                        sig_ic.get("best_signal", "?"),
                        f"IC={sig_ic.get('best_ic', 0):.4f}",
                        "trending_up",
                    )
                    _card(
                        "Strong Signals",
                        str(len(sig_ic.get("strong_signals", []))),
                        f"Weak: {len(sig_ic.get('weak_signals', []))}",
                        "filter_alt",
                    )

            # Model Diagnostics
            diag = profile.get("model_diagnostics", {})
            if diag.get("available"):
                ui.separator()
                ui.label("Model Diagnostics").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card(
                        "On Track",
                        f"{diag.get('n_models_on_track', 0)}/{diag.get('n_models_assessed', 0)}",
                        diag.get("overall_robustness", ""),
                        "verified",
                    )

            # Ensemble Distress + CVaR (from financial_health)
            _fh = profile.get("financial_health", {})
            _ens_prob = _fh.get("ensemble_distress_prob")
            _ens_label = _fh.get("ensemble_distress_label")
            _cvar = _fh.get("cvar_composite")
            if _ens_prob is not None or _cvar is not None:
                ui.separator()
                ui.label("Advanced Health Metrics").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    if _ens_prob is not None:
                        _card("Ensemble Distress", f"{_ens_prob:.0%}", _ens_label or "", "warning")
                    if _cvar is not None:
                        _card(
                            "CVaR Composite", f"{_cvar:.1f}/100", "Worst-30% tier avg", "assessment"
                        )

            # DuPont + Kelly (from hedge_fund)
            _hf = profile.get("hedge_fund", {})
            _rs = _hf.get("return_spread", {})
            _pos = _hf.get("position", {})
            _dupont = _rs.get("dupont_quality_driver")
            _kelly = _pos.get("kelly_fraction")
            if _dupont or _kelly is not None:
                ui.separator()
                ui.label("HF Advanced Metrics").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    if _dupont:
                        _card("DuPont Driver", str(_dupont), "ROE decomposition", "analytics")
                    if _kelly is not None:
                        _half_kelly = _pos.get("half_kelly_size", _kelly / 2)
                        _card(
                            "Kelly Size", f"{_half_kelly:.1%}", f"Full Kelly: {_kelly:.1%}", "speed"
                        )

            # Cross-Frequency Momentum (from multi_frequency)
            _mf = profile.get("multi_frequency", {})
            _cfm = _mf.get("cross_freq_momentum_score")
            _cfd = _mf.get("cross_freq_direction_agreement")
            _rev = _mf.get("potential_reversal_flag")
            if _cfm is not None:
                ui.separator()
                ui.label("Cross-Frequency Momentum").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card(
                        "MF Momentum",
                        f"{_cfm:+.2f}",
                        f"Agreement: {_cfd:.0%}" if _cfd else "",
                        "sync",
                    )
                    if _rev:
                        _card("Reversal Signal", "ACTIVE", "Long/short term disagree", "swap_horiz")

            # Filing Calendar
            fc = profile.get("filing_calendar", {})
            if fc.get("available"):
                ui.separator()
                ui.label("Filing Calendar").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card(
                        "Coverage",
                        f"{fc.get('coverage_ratio', 0):.0%}",
                        f"{fc.get('actual_filings_2yr', 0)}/{fc.get('expected_filings_2yr', 0)} filings",
                        "calendar_month",
                    )
                    _stale_icon = "warning" if fc.get("is_stale") else "check"
                    _card(
                        "Staleness",
                        f"{fc.get('latest_filing_age_days', 0)}d",
                        "STALE" if fc.get("is_stale") else "Fresh",
                        _stale_icon,
                    )

            # Macro Indicators
            macro_ind = profile.get("macro_indicators", {})
            if macro_ind:
                ui.separator()
                ui.label("Macro Indicators").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4 flex-wrap"):
                    for ind_name, ind_data in list(macro_ind.items())[:5]:
                        if isinstance(ind_data, dict):
                            _card(
                                ind_name.replace("_", " ").title(),
                                f"{ind_data.get('latest_value', 0):.2f}",
                                ind_data.get("latest_date", ""),
                                "analytics",
                            )

            # Market Buying Power + Product Catalysts + Supply Chain
            bp = profile.get("market_buying_power", {})
            cats = profile.get("product_catalysts", {})
            scs = profile.get("supply_chain_stress", {})
            if bp.get("available") or cats.get("available") or scs.get("available"):
                ui.separator()
                ui.label("Market Context").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    if bp.get("available"):
                        _card(
                            "Buying Power",
                            f"{bp.get('buying_power_index', 0):.0f}",
                            bp.get("demand_risk_flag", ""),
                            "shopping_cart",
                        )
                    if cats.get("available"):
                        _card(
                            "Catalyst",
                            f"{cats.get('catalyst_score', 0):.2f}",
                            cats.get("catalyst_type", ""),
                            "rocket_launch",
                        )
                    if scs.get("available"):
                        _stress_flag = "YES" if scs.get("supply_chain_stress_flag") else "NO"
                        _card(
                            "Supply Chain Stress",
                            _stress_flag,
                            f"Score: {scs.get('supply_chain_stress_score', 0):.2f}",
                            "local_shipping",
                        )

            # Institutional holders summary
            inst = profile.get("institutional_holders", {})
            if inst.get("available"):
                ui.separator()
                ui.label("Institutional Holders").classes("text-lg font-bold mt-3")
                ui.label(f"{inst.get('total_holders', 0)} holders tracked").classes(
                    "text-sm text-gray-400"
                )

            # Corporate Structure
            corp = profile.get("corporate_structure", {})
            if corp.get("available"):
                ui.separator()
                ui.label("Corporate Structure (GLEIF)").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card("Parents", str(corp.get("n_parents", 0)), "", "account_tree")
                    _card(
                        "Subsidiaries",
                        str(corp.get("n_subsidiaries", 0)),
                        f"{len(corp.get('subsidiaries_countries', []))} countries",
                        "account_tree",
                    )

            # OHLC Predictions
            ohlc = profile.get("ohlc_predictions", {})
            if ohlc.get("available") and ohlc.get("next_day"):
                nd = ohlc["next_day"]
                ui.separator()
                ui.label("OHLC Predictions (Next Day)").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    for field in ["open", "high", "low", "close"]:
                        val = nd.get(field)
                        if val is not None:
                            _card(field.upper(), f"{val:.2f}", "", "candlestick_chart")

            # Beyond Bands: Scenario Decomposition
            _bb_scenarios_shown = False
            _bb_preds = profile.get("predictions", {})
            for _bb_h_key, _bb_h_data in _bb_preds.items():
                if not isinstance(_bb_h_data, dict):
                    continue
                for _bb_var, _bb_pred_entry in _bb_h_data.items():
                    if not isinstance(_bb_pred_entry, dict):
                        continue
                    _bb_scenarios = _bb_pred_entry.get("scenarios")
                    if not _bb_scenarios or not isinstance(_bb_scenarios, list):
                        continue
                    if not _bb_scenarios_shown:
                        ui.separator()
                        ui.label("Scenario Decomposition").classes("text-lg font-bold mt-3")
                        _bb_h_title = str(_bb_h_key).replace("_", " ").title()
                        ui.label(f"{_bb_var} ({_bb_h_title})").classes("text-sm text-gray-400")
                        _bb_scenarios_shown = True
                    with ui.row().classes("gap-4"):
                        for _s in _bb_scenarios:
                            _s_label = str(_s.get("label", "?")).replace("_", " ").title()
                            _s_prob = _s.get("probability", 0)
                            _s_tgt = _s.get("target_price", 0)
                            _card(_s_label, f"${_s_tgt:.2f}", f"{_s_prob:.0%}", "casino")
                    # Skew signal
                    _bb_skew = _bb_pred_entry.get("skew_signal")
                    if _bb_skew is not None:
                        _sk_dir = "upside" if _bb_skew > 0 else "downside"
                        with ui.row().classes("gap-4 mt-2"):
                            _card("Skew", f"{_bb_skew:+.2f}", f"More {_sk_dir}", "trending_flat")
                    break  # first variable with scenarios per horizon
                if _bb_scenarios_shown:
                    break

            # Prediction Log (historical accuracy)
            plog = profile.get("prediction_log", {})
            if plog.get("n_filled", 0) > 0:
                ui.separator()
                ui.label("Prediction Track Record").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    _card(
                        "Hit Rate",
                        f"{plog.get('hit_rate', 0):.0%}",
                        f"{plog.get('n_filled', 0)} predictions evaluated",
                        "fact_check",
                    )
                    _card("Realized IC", f"{plog.get('realized_ic', 0):.4f}", "", "analytics")

            # Forward Signals (Options, Cross-Asset, Event Calendar, Regime Shifts)
            _opt = profile.get("options_signals", {})
            _ca = profile.get("cross_asset_signals", {})
            _ev = profile.get("event_calendar_signals", {})
            _rs = profile.get("predicted_regime_shifts", {})
            if any(d.get("available") for d in [_opt, _ca, _ev, _rs]):
                ui.separator()
                ui.label("Forward-Looking Signals").classes("text-lg font-bold mt-3")
                with ui.row().classes("gap-4"):
                    if _opt.get("available"):
                        _pcr = _opt.get("put_call_ratio")
                        _pcr_str = f"{_pcr:.2f}" if _pcr is not None else "N/A"
                        _stress = sum(
                            [
                                1 if _pcr is not None and _pcr > 1.0 else 0,
                                1 if (_opt.get("risk_reversal_25d") or 0) < -0.02 else 0,
                                1 if (_opt.get("variance_risk_premium") or 0) > 0.05 else 0,
                            ]
                        )
                        _badge = (
                            "RISK OFF" if _stress >= 2 else "RISK ON" if _stress == 0 else "NEUTRAL"
                        )
                        _card("Options", _badge, f"PCR={_pcr_str}", "show_chart")
                    if _ca.get("available"):
                        _rank = _ca.get("sector_rank_12m")
                        _stress_idx = _ca.get("cross_asset_stress")
                        _rank_str = f"#{_rank}/11" if _rank is not None else "N/A"
                        _card(
                            "Sector Rank",
                            _rank_str,
                            f"Stress: {_stress_idx:.2f}" if _stress_idx else "",
                            "leaderboard",
                        )
                    if _ev.get("available"):
                        _days = _ev.get("days_to_next_event")
                        _density = _ev.get("event_density_30d")
                        _days_str = f"{int(_days)}d" if _days is not None else "N/A"
                        _dens_lbl = (
                            "busy"
                            if _density and _density > 5
                            else "quiet"
                            if _density and _density <= 2
                            else "moderate"
                        )
                        _card("Next Event", _days_str, f"Calendar: {_dens_lbl}", "event")
                    if _rs.get("available"):
                        _p21 = _rs.get("prob_exit_21d")
                        _next = _rs.get("most_probable_next_regime", "unknown")
                        _p_str = f"{_p21:.0%}" if _p21 is not None else "N/A"
                        _card("Regime Shift", _p_str, f"Next: {_next}", "swap_horiz")

            # Hedge Fund Thesis (if available)
            hf = profile.get("hedge_fund", {})
            if hf.get("available"):
                ui.separator()
                ui.label("Hedge Fund Thesis").classes("text-lg font-bold mt-3")
                sc = hf.get("scorecard", {})
                pos = hf.get("position", {})
                with ui.row().classes("gap-4"):
                    if sc.get("available"):
                        _card(
                            "Grade",
                            sc.get("investment_grade", "N/A"),
                            f"Conviction {sc.get('conviction', 0)}/10",
                            "school",
                        )
                    if pos.get("available"):
                        _sig = pos.get("signal", 0)
                        _lbl = pos.get("label", "hold").upper()
                        _card("HF Signal", f"{_sig:+.2f} ({_lbl})", "", "trending_up")
                    # Show cross-pipeline fused signal if available
                    fusion = hf.get("fusion", {})
                    if fusion.get("available"):
                        _fused = fusion.get("fused_signal", 0)
                        _flbl = fusion.get("fused_label", "hold").upper()
                        _fconv = fusion.get("fused_conviction", 0)
                        _card(
                            "Fused Signal",
                            f"{_fused:+.2f} ({_flbl})",
                            f"Conviction: {_fconv:.0%}",
                            "merge_type",
                        )
                    dcf = hf.get("dcf", {})
                    if dcf.get("available") and dcf.get("intrinsic_p50"):
                        _card(
                            "Intrinsic",
                            f"${dcf['intrinsic_p50']:.2f}",
                            f"vs ${dcf.get('current_price', 0):.2f}"
                            if dcf.get("current_price")
                            else "",
                            "calculate",
                        )
                    vq = hf.get("valuation_quality", {})
                    if vq.get("available"):
                        _card(
                            "Quality",
                            f"{vq.get('quality_score', 0):.0f}/100",
                            vq.get("quadrant", "").replace("_", " ").title(),
                            "diamond",
                        )
                # Advanced methods row
                adv = hf.get("advanced", {})
                if adv.get("available"):
                    with ui.row().classes("gap-4 mt-2"):
                        _card(
                            "Piotroski",
                            f"{adv.get('piotroski_f_score', 0)}/9",
                            adv.get("piotroski_label", ""),
                            "checklist",
                        )
                        z_dp = adv.get("altman_z_double_prime")
                        if z_dp:
                            _card(
                                "Altman Z''",
                                f"{z_dp:.2f}",
                                adv.get("altman_z_dp_zone", ""),
                                "assessment",
                            )
                        torp = adv.get("earnings_torpedo", {})
                        if torp.get("torpedo_risk", 0) > 25:
                            _card(
                                "Torpedo Risk",
                                f"{torp['torpedo_risk']}%",
                                f"{len(torp.get('flags', []))} flags",
                                "warning",
                            )

            # Extended models summary
            ext = profile.get("extended_models", {})
            if ext:
                available_count = sum(
                    1 for v in ext.values() if isinstance(v, dict) and v.get("available")
                )
                ui.separator()
                ui.label("Advanced Model Results").classes("text-lg font-bold mt-4")
                ui.label(f"{available_count} of {len(ext)} models produced results").classes(
                    "monokai-muted text-sm"
                )

                _model_labels = {
                    "transfer_entropy": "Transfer Entropy",
                    "cycle_decomposition": "Cycle Decomposition",
                    "candlestick_patterns": "Candlestick Patterns",
                    "copula": "Copula Tail Risk",
                    "conformal_prediction": "Conformal Intervals",
                    "dtw_analogs": "DTW Analogs",
                    "shap_explanations": "SHAP Explainability",
                    "sobol_sensitivity": "Sobol Sensitivity",
                    "particle_filter": "Particle Filter",
                    "transformer": "Transformer NN",
                    "granger_causality": "Granger Causality",
                    "dual_regimes": "Dual Regimes",
                    "walk_forward": "Walk-Forward",
                    "burnout": "Burn-Out Calibration",
                    "genetic_optimizer": "Genetic Optimizer",
                    "time_varying_granger": "Time-Varying Granger",
                    "multivariate_monte_carlo": "Multivariate MC",
                }
                columns = [
                    {"name": "model", "label": "Model", "field": "model"},
                    {"name": "status", "label": "Status", "field": "status"},
                    {"name": "detail", "label": "Key Result", "field": "detail"},
                ]
                rows = []
                for key in sorted(ext.keys()):
                    data = ext[key]
                    if not isinstance(data, dict):
                        continue
                    avail = data.get("available", False)
                    label = _model_labels.get(key, key.replace("_", " ").title())
                    detail = ""
                    if key == "walk_forward" and avail:
                        detail = f"Best: {data.get('overall_best_model', '?')}"
                    elif key == "burnout" and avail:
                        detail = "Converged" if data.get("converged") else "Running"
                    elif key == "candlestick_patterns" and avail:
                        detail = f"{data.get('n_patterns', 0)} patterns"
                    elif key == "time_varying_granger" and avail:
                        detail = f"{len(data.get('emerging_pairs', []))} emerging"
                    elif key == "multivariate_monte_carlo" and avail:
                        sp = data.get("survival_probability")
                        detail = f"Surv: {sp:.1%}" if sp else ""
                    elif key == "granger_causality" and avail:
                        detail = f"{data.get('n_significant_pairs', 0)} causal links"
                    elif key == "copula" and avail:
                        detail = f"Best: {data.get('best_copula', '?')}"
                    rows.append(
                        {
                            "model": label,
                            "status": "OK" if avail else "--",
                            "detail": detail,
                        }
                    )
                if rows:
                    ui.table(columns=columns, rows=rows).classes("w-full mt-2")

            return
        except Exception as exc:
            logger.debug("Profile table render failed (optional): %s", exc)

    # Welcome screen
    ui.label("Welcome to Operator 1").classes("text-3xl font-bold")
    ui.label("Point-in-Time Financial Analysis").classes("text-lg text-gray-400")
    ui.separator()
    ui.label("25 markets | $95T+ coverage | 25+ math models").classes("text-gray-500")

    with ui.row().classes("gap-4 mt-6"):
        ui.button(
            "Start New Analysis",
            icon="search",
            on_click=(lambda: tabs.set_value("New Analysis")) if tabs else None,
        ).classes("bg-monokai-purple")
        ui.button(
            "Configure API Keys",
            icon="key",
            on_click=(lambda: tabs.set_value("Settings")) if tabs else None,
        ).classes("bg-monokai-surface")

    # History table
    if state.history:
        ui.label("Recent Analyses").classes("text-xl font-bold mt-8")
        columns = [
            {"name": "company", "label": "Company", "field": "company"},
            {"name": "market", "label": "Market", "field": "market"},
            {"name": "date", "label": "Date", "field": "date"},
            {"name": "status", "label": "Status", "field": "status"},
        ]
        ui.table(columns=columns, rows=state.history[:10]).classes("w-full")


def _card(title: str, value: str, subtitle: str, icon: str):
    with ui.card().classes("p-4 min-w-48"):
        with ui.row().classes("items-center gap-2"):
            ui.icon(icon).classes("text-2xl monokai-purple")
            ui.label(title).classes("text-sm text-gray-400")
        ui.label(value).classes("text-2xl font-bold mt-1")
        if subtitle:
            ui.label(subtitle).classes("text-sm text-gray-500")


# ---------------------------------------------------------------------------
# Live run monitoring (file-based, never owns the pipeline)
# ---------------------------------------------------------------------------

_STATUS_STYLES = {
    "running": ("RUNNING", "text-green-400"),
    "idle": ("IDLE", "text-gray-500"),
    "done": ("DONE", "text-blue-400"),
    "failed": ("FAILED", "text-red-400"),
    "stale": ("STALE", "text-orange-400"),
}


class _LogFollower:
    """Incrementally read a log file written by another process.

    The pipeline writes its log directly, so the dashboard only needs the
    bytes appended since the previous poll.  On first sight (or after a
    rotation/truncation) it starts near the end instead of replaying a
    multi-megabyte file through the UI.
    """

    _TAIL_BYTES = 32 * 1024

    def __init__(self) -> None:
        self._path = ""
        self._inode: int | None = None
        self._offset = 0
        self._partial = ""

    def read(self, path: str) -> list[str]:
        if not path:
            return []
        try:
            stat = os.stat(path)
        except OSError:
            return []
        if path != self._path or stat.st_ino != self._inode or stat.st_size < self._offset:
            self._path = path
            self._inode = stat.st_ino
            self._offset = max(0, stat.st_size - self._TAIL_BYTES)
            self._partial = ""
        try:
            with open(path, "rb") as handle:
                handle.seek(self._offset)
                chunk = handle.read()
                self._offset = handle.tell()
        except OSError:
            return []
        if not chunk:
            return []
        text = self._partial + chunk.decode("utf-8", "replace")
        lines = text.splitlines()
        if text.endswith(("\n", "\r")):
            self._partial = ""
        else:
            self._partial = lines.pop() if lines else text
        return [line.rstrip("\r") for line in lines]


class _RunMonitor:
    """Handle returned by :func:`render_run_monitor`."""

    def __init__(self, refresh) -> None:
        self.refresh = refresh


def _stop_and_notify() -> None:
    """Stop the recorded run and tell the user what actually happened."""
    result = rc.stop_run()
    if result.get("ok"):
        ui.notify(f"Stop signal sent to pid {result['pid']}.", type="warning")
        state.add_history(
            {
                "company": state.company,
                "market": state.market_id,
                "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "status": "Stopped",
            }
        )
        return
    reason = result.get("reason", "unknown")
    if reason == "not_running":
        ui.notify("No pipeline run is active.", type="info")
    elif reason == "already_dead":
        ui.notify("The run process is already gone; state marked as failed.", type="warning")
    else:
        ui.notify(f"Could not stop the run: {reason}", type="negative")


def render_run_monitor(compact: bool = False) -> _RunMonitor:
    """Live monitor fed only by ``cache/run_state`` telemetry.

    Polls once per second and never holds a process handle, so it keeps
    working across page reloads and dashboard restarts.  ``compact=True``
    omits the event list and the log pane (used on the New Analysis tab).
    """
    follower = _LogFollower()

    with ui.card().classes("w-full bg-monokai-card p-4 mt-2"):
        with ui.row().classes("w-full items-center justify-between"):
            with ui.row().classes("items-center gap-2"):
                ui.icon("monitor_heart").classes("text-xl monokai-purple")
                ui.label("Pipeline Monitor").classes("text-lg font-bold")
                status_pill = ui.label("● IDLE").classes("text-xs font-bold text-gray-500")
            meta_label = ui.label("").classes("text-xs text-gray-500")
        stage_label = ui.label("No run recorded yet.").classes("text-sm mt-1")
        with ui.row().classes("w-full items-center gap-3 mt-1"):
            progress = ui.linear_progress(value=0, show_value=False).classes("flex-1")
            progress_text = ui.label("").classes("text-xs text-gray-400 w-32 text-right")
        timing_label = ui.label("").classes("text-xs text-gray-500")
        error_label = ui.label("").classes("text-xs text-red-400")
        error_label.set_visibility(False)

        events_labels: list[Any] = []
        log_area = None
        if not compact:
            ui.separator()
            with ui.row().classes("w-full items-start gap-6"):
                with ui.column().classes("flex-1 gap-0"):
                    ui.label("Recent events").classes("text-xs uppercase text-gray-500")
                    for _ in range(6):
                        row = ui.label("").classes("text-xs font-mono text-gray-400")
                        row.set_visibility(False)
                        events_labels.append(row)
                with ui.column().classes("flex-1 gap-0"):
                    ui.label("Run log").classes("text-xs uppercase text-gray-500")
                    log_area = ui.log(max_lines=200).classes("w-full h-48 text-xs")

    def refresh() -> None:
        st = rc.status()
        state_name = st.get("state", "idle")
        text, color = _STATUS_STYLES.get(state_name, _STATUS_STYLES["idle"])
        status_pill.set_text(f"● {text}")
        status_pill.classes(replace=f"text-xs font-bold {color}")

        run_id = st.get("run_id") or ""
        pid = st.get("pid")
        meta_parts = []
        if run_id:
            meta_parts.append(run_id)
        if pid:
            meta_parts.append(f"pid {pid}")
        meta_label.set_text(" · ".join(meta_parts))

        if state_name == "idle":
            stage_label.set_text("No run recorded yet.")
        else:
            stage = st.get("stage") or "starting"
            label = st.get("stage_label") or ""
            stage_label.set_text(f"{stage} — {label}" if label and label not in stage else stage)

        fraction = rc.progress_fraction(st)
        if fraction is None:
            progress.set_visibility(False)
            progress_text.set_text("")
        else:
            progress.set_visibility(True)
            progress.value = fraction
            total = st.get("total")
            if isinstance(total, int) and total > 0:
                progress_text.set_text(f"sub-stage {st.get('index', 0)}/{total}")
            else:
                progress_text.set_text(f"{fraction:.0%}")

        timing_parts = []
        if state_name != "idle":
            timing_parts.append(f"elapsed {rc.format_elapsed(st.get('elapsed_s'))}")
        if st.get("stage_age_s") is not None:
            timing_parts.append(f"stage {rc.format_elapsed(st.get('stage_age_s'))}")
        heartbeat_age = st.get("heartbeat_age_s")
        if state_name == "running":
            age_text = (
                "no heartbeat"
                if heartbeat_age is None
                else f"heartbeat {rc.format_elapsed(heartbeat_age)} ago"
            )
            timing_parts.append(age_text)
        timing_label.set_text(" · ".join(timing_parts))
        if state_name == "running" and heartbeat_age is not None and heartbeat_age > 60:
            timing_label.classes(replace="text-xs text-orange-400")
        else:
            timing_label.classes(replace="text-xs text-gray-500")

        error = st.get("last_error") or ""
        if state_name == "stale":
            error = error or "Telemetry says running, but the process is gone."
        error_label.set_text(error)
        error_label.set_visibility(bool(error))

        if events_labels:
            events = list(reversed(st.get("events") or []))[: len(events_labels)]
            for index, row in enumerate(events_labels):
                if index < len(events):
                    event = events[index]
                    stamp = str(event.get("ts", ""))[11:19]
                    message = str(event.get("message") or "")[:120]
                    row.set_text(f"{stamp}  {event.get('event', '')}  {message}".strip())
                    row.set_visibility(True)
                else:
                    row.set_visibility(False)

        if log_area is not None:
            for line in follower.read(st.get("log_path") or ""):
                log_area.push(line)

    refresh()
    ui.timer(1.0, refresh)
    return _RunMonitor(refresh)


def _render_live_run_banner() -> None:
    """One-line run banner on the Home tab, hidden while idle."""
    with (
        ui.card().classes("w-full p-3 mb-4 border-l-4") as card,
        ui.row().classes("w-full items-center gap-3"),
    ):
        play_icon = ui.icon("play_circle").classes("text-xl")
        error_icon = ui.icon("error").classes("text-xl text-red-400")
        error_icon.set_visibility(False)
        label = ui.label("").classes("text-sm flex-1")
        elapsed = ui.label("").classes("text-xs text-gray-400")
        progress = ui.linear_progress(value=0, show_value=False).classes("w-40")

    # The banner must exist even when idle: a run can be started from another
    # browser tab, and the timer has to be able to reveal it.
    card.set_visibility(False)

    def refresh() -> None:
        current = rc.status(include_events=False)
        state_name = current.get("state", "idle")
        if state_name == "idle":
            card.set_visibility(False)
            return
        card.set_visibility(True)
        text, color = _STATUS_STYLES.get(state_name, _STATUS_STYLES["idle"])
        stage = current.get("stage") or ""
        stage_label = current.get("stage_label") or ""
        pid = current.get("pid")
        parts = [text]
        if stage:
            parts.append(
                stage + (f" — {stage_label}" if stage_label and stage_label not in stage else "")
            )
        if pid:
            parts.append(f"pid {pid}")
        label.set_text(" · ".join(parts))
        failed = state_name == "failed"
        play_icon.set_visibility(not failed)
        error_icon.set_visibility(failed)
        play_icon.classes(replace=f"text-xl {color}")
        elapsed.set_text(rc.format_elapsed(current.get("elapsed_s")))
        fraction = rc.progress_fraction(current)
        progress.set_visibility(fraction is not None)
        if fraction is not None:
            progress.value = fraction

    refresh()
    ui.timer(2.0, refresh)


# ---------------------------------------------------------------------------
# Page: New Analysis
# ---------------------------------------------------------------------------


def render_analyze():
    """New Analysis page -- non-linear form."""
    ui.label("New Analysis").classes("text-2xl font-bold")
    ui.separator()

    # LLM Provider (NEVER auto-select)
    providers = get_llm_providers(state.keys)
    ui.label("LLM Provider").classes("text-lg font-bold mt-4")
    ui.label("Choose which AI model generates report narratives").classes("text-sm text-gray-400")

    provider_options = {p["id"]: p["name"] for p in providers if p["active"]}
    if provider_options:
        # NiceGUI renders the widget on construction; the handle is not read back.
        ui.select(
            options=provider_options,
            value=state.llm_provider or next(iter(provider_options)),
            on_change=lambda e: setattr(state, "llm_provider", e.value),
        ).classes("w-64")
    else:
        ui.label("No LLM keys configured. Go to Settings to add API keys.").classes("text-red-400")

    ui.separator()

    # Market Selection
    ui.label("Market Selection").classes("text-lg font-bold mt-4")
    regions = get_regions()

    with ui.row().classes("gap-4"):
        ui.select(
            options=regions,
            value=state.region or (regions[0] if regions else ""),
            label="Region",
            on_change=lambda e: _update_markets(e.value, market_select),
        ).classes("w-48")

        market_select = ui.select(options={}, label="Market").classes("w-64")

        if state.region:
            _update_markets(state.region, market_select)

    ui.separator()

    # Company
    ui.label("Company").classes("text-lg font-bold mt-4")
    # Ticker only. The market AND the company's country are now derived from the ticker
    # (`operator1.clients.ticker_resolver`): the market from the exchange the shares trade on, the
    # country from the company's own metadata. So the market selector above is an OVERRIDE, not a
    # prerequisite, and this field takes the bare ticker (suffixes like `.T`/`.SW` are fine).
    ui.input(
        label="Ticker (e.g. AAPL, 7203.T, NESN.SW)",
        value=state.company,
        on_change=lambda e: setattr(state, "company", e.value),
    ).classes("w-96")
    ui.label(
        "Market and country are resolved from the ticker. Use the Market selector only to override."
    ).classes("text-xs text-gray-400")

    ui.separator()

    # Options
    ui.label("Where to run").classes("text-lg font-bold mt-4")

    def _set_execution_mode(mode: str) -> None:
        """Set exactly one execution mode.

        A radio is used rather than two switches because three switches can
        express states that cannot execute (both on), and the run branch would
        then silently pick one. The bool fields are kept in sync because the
        run path and the persisted state already read them.
        """
        state.execution_mode = mode
        state.kaggle_mode = mode == "kaggle"
        state.github_mode = mode == "github"
        state.save()

    ui.radio(
        {
            "local": "Local machine",
            "github": "GitHub Actions (free on this public repo)",
        },
        value=state.execution_mode if state.execution_mode in ("local", "github") else "github",
        on_change=lambda e: _set_execution_mode(e.value),
    ).props("inline").classes("gap-4")
    ui.label(
        "GitHub Actions runs the same workflow CI uses. Kaggle is switched off "
        "because its kernel queue never dispatched (upstream issue, still open) -- "
        "see plans/kaggle-queued-is-a-known-issue.md."
    ).classes("text-xs text-gray-400")

    ui.label("Pipeline Options").classes("text-lg font-bold mt-4")
    with ui.column().classes("gap-2"):
        ui.switch(
            "Discover linked entities (competitors, suppliers)",
            value=not state.skip_linked,
            on_change=lambda e: setattr(state, "skip_linked", not e.value),
        )
        ui.switch(
            "Run temporal models (forecasting, burn-out)",
            value=not state.skip_models,
            on_change=lambda e: setattr(state, "skip_models", not e.value),
        )
        ui.switch(
            "Generate PDF report",
            value=state.gen_pdf,
            on_change=lambda e: setattr(state, "gen_pdf", e.value),
        )

    # Advanced options (expandable)
    _adv = {
        "years": 2.0,
        "end_date": "",
        "output_dir": "cache",
        "verbose": False,
        "skip_report": False,
    }

    with (
        ui.expansion("Advanced Options", icon="settings").classes("w-full mt-2"),
        ui.column().classes("gap-3 p-2"),
    ):
        with ui.row().classes("items-center gap-4"):
            ui.label("Lookback years").classes("w-40 text-sm")
            ui.number(
                value=_adv["years"],
                step=0.5,
                format="%.1f",
                on_change=lambda e: _adv.update({"years": e.value}),
            ).classes("w-24")
        with ui.row().classes("items-center gap-4"):
            ui.label("End date (backtest)").classes("w-40 text-sm")
            # Date choices are QUARTER ENDS ONLY, because financial statements are period-end
            # dated: a filing's date is always Mar 31 / Jun 30 / Sep 30 / Dec 31, so offering a
            # free-text calendar date invited dates no filing can carry. The list is collapsed
            # inside an expansion so 12 quarters do not dominate the panel, and the newest entry
            # is the last COMPLETED quarter (the quarter we are in has not been filed yet).
            _quarters = quarter_end_dates()
            with ui.expansion(f"{_quarters[0]} (latest quarter)", icon="event").classes("w-64"):
                # The "no override" state must be an ACTUAL option. Passing `value=""` when ""
                # is not in `options` raises `ValueError: Invalid value: ` inside NiceGUI, which
                # returned HTTP 500 for the whole page -- caught by booting the dashboard, not by
                # any static test. A sentinel label keeps "use today" selectable and obvious.
                _TODAY_OPT = "(use today)"
                ui.select(
                    options=[_TODAY_OPT, *_quarters],
                    value=_TODAY_OPT,
                    label="Quarter end",
                    on_change=lambda e: _adv.update(
                        {"end_date": "" if e.value == _TODAY_OPT else e.value}
                    ),
                ).classes("w-56")
                ui.label("Filing period ends only. Newest = last completed quarter.").classes(
                    "text-xs text-gray-400"
                )
        with ui.row().classes("items-center gap-4"):
            ui.label("PIT alignment").classes("w-40 text-sm")
            # There is no longer a switch: `main.py` removed `--pit-mode` and
            # the shared merge is always point-in-time. The old select still
            # sent `--pit-mode report_date`, which argparse rejected outright,
            # so every Dashboard "Run Analysis" failed before starting.
            ui.label("Filing date (strict PIT, no override)").classes("text-xs text-green-400")
        with ui.row().classes("items-center gap-4"):
            ui.label("Output directory").classes("w-40 text-sm")
            ui.input(
                value="cache", on_change=lambda e: _adv.update({"output_dir": e.value})
            ).classes("w-48")
        ui.switch(
            "Skip report generation",
            value=False,
            on_change=lambda e: _adv.update({"skip_report": e.value}),
        )
        ui.switch(
            "Verbose debug logging",
            value=False,
            on_change=lambda e: _adv.update({"verbose": e.value}),
        )

        ui.separator().classes("my-2")
        ui.label("Performance Settings").classes("text-sm font-bold text-gray-300")
        with ui.row().classes("items-center gap-4"):
            ui.label("Forecasting mode").classes("w-40 text-sm")
            ui.select(
                options={
                    "fast": "Fast (~13s, ETS ensemble)",
                    "full": "Full (~30s, parallel + batched LSTM)",
                },
                value=_get_config_value("forecasting", "mode", "fast"),
                on_change=lambda e: _set_config_value("forecasting", "mode", e.value),
            ).classes("w-56")
        with ui.row().classes("items-center gap-4"):
            ui.label("Frequency pipeline").classes("w-40 text-sm")
            ui.select(
                options={
                    "parallel": "Parallel (fast, 4+ cores)",
                    "sequential": "Sequential (low memory)",
                },
                value=_get_config_value("frequency_pipeline", "mode", "parallel"),
                on_change=lambda e: _set_config_value("frequency_pipeline", "mode", e.value),
            ).classes("w-56")
        with ui.row().classes("items-center gap-4"):
            ui.label("LLM key rotation").classes("w-40 text-sm")
            ui.select(
                options={
                    "auto": "Auto-detect (default)",
                    "per_call": "Per-call (free-tier keys)",
                    "on_failure": "On-failure (paid keys)",
                },
                value=_get_config_value("llm_key_rotation", None, "auto"),
                on_change=lambda e: _set_config_value("llm_key_rotation", None, e.value),
            ).classes("w-56")

    ui.separator()

    # ------------------------------------------------------------------
    # Run control
    #
    # The pipeline is spawned detached and the UI only reads telemetry.
    # Never await a subprocess here: the click handler belongs to a
    # browser session, and the session does not own the run.
    # ------------------------------------------------------------------
    monitor = render_run_monitor(compact=True)

    def run_pipeline():
        state.save()
        if not state.company:
            ui.notify("Enter a ticker to analyse.", type="warning")
            return
        # The market is an OVERRIDE, not a prerequisite: if the selector is empty we resolve it
        # from the ticker, which is the whole point of ticker-only entry. `main.py` does the same
        # when `--market` is omitted, so the dashboard and the CLI now agree.
        _explicit_market = bool(state.market_id)
        if not _explicit_market:
            from operator1.clients.ticker_resolver import resolve_ticker

            _res = resolve_ticker(state.company)
            if not _res.resolved:
                ui.notify(
                    f"Could not resolve a market for '{state.company}'. Pick one explicitly.",
                    type="warning",
                    timeout=8000,
                )
                return
            # Report the resolution for the user, but do NOT persist it as an explicit choice:
            # `main.py` resolves the same ticker to the same market, so leaving `--market` off
            # keeps one code path and would surface a resolver regression instead of hiding it.
            ui.notify(
                f"Resolved {state.company} -> {_res.market_id} ({_res.source})",
                type="info",
                timeout=5000,
            )

        # `--market` is passed ONLY when the user picked one explicitly. Omitting it makes
        # `main.py` resolve the market from the ticker itself, so the dashboard and the CLI share
        # one resolution path instead of the dashboard pre-empting it. Resolution above guarantees
        # `state.market_id` is set, but passing it would mask a resolver regression from the CLI.
        cmd = [
            sys.executable,
            "main.py",
            "--company",
            state.company,
            "--years",
            str(_adv.get("years", 2.0)),
            "--output-dir",
            _adv.get("output_dir", "cache"),
        ]
        if _explicit_market:
            cmd.extend(["--market", state.market_id])
        if state.skip_linked:
            cmd.append("--skip-linked")
        if state.skip_models:
            cmd.append("--skip-models")
        if _adv.get("skip_report"):
            cmd.append("--skip-report")
        if state.gen_pdf:
            cmd.append("--pdf")
        if _adv.get("end_date"):
            cmd.extend(["--end-date", _adv["end_date"]])
        if _adv.get("verbose"):
            cmd.append("--verbose")
        if state.llm_provider:
            cmd.extend(["--llm-provider", state.llm_provider])

        # Kaggle mode: package this run for Kaggle's GPU/CPU box instead of
        # executing locally.  The kaggle_runner builds a private dataset with
        # the repo + kaggle.env keys, pushes a kernel that runs main.py there,
        # and streams status/log events back on the same telemetry channel the
        # local monitor already reads.
        if state.execution_mode == "github":
            # Dispatch a GitHub Actions run instead of executing here. Requires
            # the `gh` CLI to be authenticated on the machine running the
            # dashboard; if it is not, say so plainly rather than pretending a
            # run started.
            import shutil as _shutil
            import subprocess as _subprocess

            if _shutil.which("gh") is None:
                ui.notify(
                    "GitHub mode needs the `gh` CLI on PATH. Install it, then run `gh auth login`.",
                    type="negative",
                    timeout=8000,
                )
                return
            if not state.company:
                ui.notify("Enter a ticker first.", type="warning")
                return
            if not state.market_id:
                # Same resolution rule as the local path, so GitHub dispatch cannot demand a
                # market the local path would have inferred.
                from operator1.clients.ticker_resolver import resolve_ticker

                _res = resolve_ticker(state.company)
                if not _res.resolved:
                    ui.notify(
                        f"Could not resolve a market for '{state.company}'. Pick one explicitly.",
                        type="warning",
                        timeout=8000,
                    )
                    return
                state.market_id = _res.market_id
            # The pipeline workflow takes the same arguments main.py takes.
            # It is separate from tests.yml, which only runs the suite.
            gh_cmd = [
                "gh",
                "workflow",
                "run",
                "pipeline.yml",
                "--ref",
                "feature/hygiene-typecheck-loop-closure",
                "-f",
                f"market={state.market_id}",
                "-f",
                f"company={state.company}",
            ]
            try:
                proc = _subprocess.run(
                    gh_cmd, capture_output=True, text=True, timeout=60, check=False
                )
            except _subprocess.SubprocessError as exc:
                ui.notify(f"gh dispatch failed: {exc}", type="negative", timeout=8000)
                return
            if proc.returncode != 0:
                # `gh` reports dispatch failures on stderr. There is no pipe to
                # drain here (subprocess.run is synchronous and bounded), and the
                # dashboard-decoupling guard forbids reading the process' output
                # stream anyway, so only stderr is inspected.
                detail = (proc.stderr or "").strip().splitlines()
                first = detail[0] if detail else f"exit {proc.returncode}"
                ui.notify(f"GitHub dispatch failed: {first}", type="negative", timeout=10000)
                return
            state.add_history(
                {
                    "company": state.company,
                    "market": state.market_id,
                    "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "status": "Dispatched to GitHub",
                    "pid": "-",
                }
            )
            monitor.refresh()
            ui.notify(
                "GitHub Actions run dispatched. Track it with `gh run list` or on the Actions tab.",
                type="positive",
                timeout=8000,
            )
            return

        if state.execution_mode == "kaggle" or state.kaggle_mode:
            # Kaggle is switched off: its kernel queue never dispatched this suite
            # (upstream issue Kaggle/kaggle-cli#1169, still open), so a run started
            # here would sit QUEUED indefinitely and look like a hang. Refuse
            # loudly rather than spend quota on a kernel that will not start.
            ui.notify(
                "Kaggle mode is switched off. Its queue never dispatched the suite "
                "(open upstream issue). Use GitHub Actions or Local instead.",
                type="warning",
                timeout=8000,
            )
            return

        # RULE-6 OUTCOME (ledger R109): this 59-line block is the ONLY Kaggle dispatch path
        # and it is behind `if False` because Kaggle mode is switched off above (upstream
        # Kaggle/kaggle-cli#1169 never dispatches the queue). It is dead code kept as the
        # reference for when that issue closes -- NOT an oversight. vulture reports it at
        # 100% confidence ("unsatisfiable 'if'"), which is correct and is why it is stated
        # here rather than left to a comment nobody reads. When the upstream issue closes,
        # the fix is to delete the guard above and this `if False` together.
        if False:  # pragma: no cover - retained Kaggle dispatch, unreachable by design
            job_dir = Path("cache/kaggle")
            job_dir.mkdir(parents=True, exist_ok=True)
            job_path = job_dir / "job.json"
            # The kernel appends its own --output-dir /kaggle/working/cache, so
            # drop the local one from main_args to avoid a duplicate flag.
            kaggle_args = list(cmd[2:])  # drop "python main.py"
            for _i, _a in enumerate(kaggle_args):
                if _a == "--output-dir" and _i + 1 < len(kaggle_args):
                    del kaggle_args[_i : _i + 2]
                    break
            job_path.write_text(
                json.dumps(
                    {
                        "market": state.market_id,
                        "company": state.company,
                        "main_args": kaggle_args,
                        "created_at": datetime.now().astimezone().isoformat(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            kaggle_cmd = [
                sys.executable,
                "-m",
                "operator1.monitoring.kaggle_runner",
                "--job",
                str(job_path),
            ]
            result = rc.start_run(
                kaggle_cmd,
                run_id=f"kaggle:{state.market_id}:{state.company}",
                company=state.company,
                market=state.market_id,
            )
            if not result.get("ok"):
                ui.notify(
                    f"Could not start Kaggle run: {result.get('reason', 'unknown')}",
                    type="negative",
                )
                return
            ui.notify(
                f"Kaggle run started (pid {result['pid']}). Pushing dataset + kernel...",
                type="positive",
                timeout=8000,
            )
            state.add_history(
                {
                    "company": state.company,
                    "market": state.market_id,
                    "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                    "status": "Running on Kaggle",
                    "pid": result["pid"],
                }
            )
            monitor.refresh()
            return

        result = rc.start_run(
            cmd,
            run_id=f"{state.market_id}:{state.company}",
            company=state.company,
            market=state.market_id,
        )
        if not result.get("ok"):
            if result.get("reason") == "already_running":
                ui.notify(
                    f"A run is already active (pid {result.get('pid')}).",
                    type="warning",
                )
            else:
                ui.notify(
                    f"Could not start the pipeline: {result.get('reason', 'unknown')}",
                    type="negative",
                )
            return

        ui.notify(f"Pipeline started (pid {result['pid']}).", type="positive")
        state.add_history(
            {
                "company": state.company,
                "market": state.market_id,
                "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "status": "Running",
                "pid": result["pid"],
            }
        )
        monitor.refresh()

    with ui.row().classes("items-center gap-3 mt-4"):
        ui.button("Run Analysis", icon="play_arrow", on_click=run_pipeline).classes(
            "bg-monokai-purple text-white"
        )
        ui.button(
            "Stop",
            icon="stop",
            on_click=lambda: _stop_and_notify(),
        ).props("outline color=negative")


def _update_markets(region: str, market_select):
    """Populate the market list for a region, WITHOUT preselecting one.

    This used to force `state.market_id` to the first option. That was fine when the market was
    mandatory and the user was the source of truth for the country — but it makes ticker-only
    entry impossible, because the resolution in `run_pipeline` only fires when the market is
    EMPTY. Preselecting silently answered a question the ticker should answer, and answered it
    with whichever market happened to sort first.
    """
    state.region = region
    markets = get_markets_for_region(region)
    options = {m["id"]: m["label"] for m in markets}
    market_select.options = options
    # Keep a market the user already chose; otherwise leave it unset so the ticker decides.
    if state.market_id and state.market_id in options:
        market_select.value = state.market_id
    market_select.update()


# ---------------------------------------------------------------------------
# Page: Accuracy -- is the forecast any good?
#
# Deliberately separate from the Report tab. Report answers "what does this
# company look like" (price, survival, health, sentiment). This answers "is the
# prediction any good" (coverage vs nominal, width, IC). They have different
# data sources: Report reads the company profile, Accuracy reads the scored
# prediction ledger written by `make score`.
# ---------------------------------------------------------------------------


def _load_metrics() -> dict:
    """Read the scored-prediction report, or ``{}`` when it does not exist.

    Cached on the file's mtime so the charts are not rebuilt on every page
    visit -- plotly figure construction is not free and this page is a viewer.
    """
    path = Path("cache") / "prediction_metrics.json"
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return {}
    cached = getattr(_load_metrics, "_cache", None)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("could not read %s: %s", path, exc)
        return {}
    _load_metrics._cache = (stamp, data)  # type: ignore[attr-defined]
    return data


def _load_metric_history() -> list[dict]:
    """Coverage snapshots across successive scoring runs, oldest first."""
    path = Path("cache") / "prediction_metrics_history.jsonl"
    if not path.exists():
        return []
    out: list[dict] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError as exc:
                # INTENTIONAL: a torn final history line is skipped, so the entry is LOST from the
                # rendered history.
                logger.debug("dashboard: skipping malformed history line: %s", exc)
                continue  # a truncated final line must not lose the history
            if isinstance(entry, dict):
                out.append(entry)
    except OSError as exc:
        logger.warning("could not read %s: %s", path, exc)
    return out


def _accuracy_no_data_panel(report: dict) -> None:
    """Explain why there is nothing to show, and how to fix it.

    The metrics file exists from the first run but reports n_scored: 0 until
    predictions have matured past their target date -- so this is the ordinary
    first-visit state, not an error. Saying so is the difference between "the
    app is broken" and "come back in five days".
    """
    n = report.get("n_scored", 0) if report else 0
    with ui.card().classes("p-4 max-w-3xl"):
        ui.label("No scored predictions yet").classes("text-lg font-bold")
        if not report:
            ui.label("No metrics file found. Scoring has not been run in this workspace.").classes(
                "text-sm text-gray-400"
            )
        else:
            ui.label(
                f"Scoring has run, but {n} predictions have realised outcomes so far."
            ).classes("text-sm text-gray-400")
        ui.label(
            "A prediction can only be scored once its target date has passed, so a "
            "fresh run reports zero until then."
        ).classes("text-sm text-gray-400 mt-2")
        ui.label("To score what is due now:").classes("text-sm mt-3")
        ui.code("make score\nmake score-report       # metrics only, no fetch")
        ui.label("Charts appear here once at least one prediction has been scored.").classes(
            "text-sm text-gray-400 mt-2"
        )


def _accuracy_charts_panel(report: dict) -> None:
    """Render the evaluation charts, skipping any without data."""
    from operator1.monitoring.evaluation_charts import (
        CHART_FUNCTIONS,
        DEFAULT_CHARTS,
        build_charts,
        coverage_history,
    )

    built = build_charts(report, DEFAULT_CHARTS)

    history_fig = None
    try:
        history_fig = coverage_history(_load_metric_history())
    except Exception as exc:
        logger.warning("coverage history chart failed: %s", exc)

    if not built and history_fig is None:
        _accuracy_no_data_panel(report)
        return

    overall = report.get("overall") or {}
    with ui.row().classes("gap-6 flex-wrap"):
        for label, key in (
            ("scored", "n_scored"),
            ("MAE", "mae"),
            ("coverage", "coverage"),
            ("mean width", "mean_width"),
            ("hit rate", "hit_rate"),
        ):
            val = report.get(key) if key == "n_scored" else overall.get(key)
            with ui.card().classes("p-3 min-w-32"):
                ui.label(label).classes("text-xs text-gray-400")
                try:
                    shown = f"{int(val)}" if key == "n_scored" else f"{float(val):.4g}"
                except (TypeError, ValueError):
                    shown = "n/a"
                ui.label(shown).classes("text-lg font-bold")

    # Cross-sectional metrics need several companies on the same target date.
    # Say so rather than leaving two blank panels, which reads as a bug.
    cs = report.get("cross_sectional") or {}
    cs_usable = (
        any(isinstance(b, dict) and b.get("n_cross_sections") for b in cs.values())
        if isinstance(cs, dict)
        else False
    )
    if not cs_usable:
        ui.label(
            "Cross-sectional IC is not shown: it needs at least 5 companies scored "
            "against the same target date, and this workspace has fewer."
        ).classes("text-sm text-gray-400 mt-2")

    if history_fig is not None:
        ui.label("Coverage over successive scoring runs").classes("text-lg font-bold mt-4")
        ui.plotly(history_fig).classes("w-full h-80")

    for name in DEFAULT_CHARTS:
        fig = built.get(name)
        if fig is None:
            continue
        desc = CHART_FUNCTIONS[name][1]
        ui.label(desc).classes("text-lg font-bold mt-4")
        ui.plotly(fig).classes("w-full h-80")


def render_accuracy():
    """Accuracy page: measures whether the published intervals are honest."""
    ui.label("Prediction Accuracy").classes("text-2xl font-bold")
    ui.label(
        "Measurement only -- no gates. Coverage and width must be read together: "
        "wide intervals always cover."
    ).classes("text-sm text-gray-400 mb-4")

    report = _load_metrics()
    try:
        _accuracy_charts_panel(report)
    except Exception as exc:
        # The page is a viewer; a chart failure must never take the app down.
        logger.error("accuracy page failed: %s", exc, exc_info=True)
        ui.label(f"Could not render accuracy charts: {exc}").classes("text-red-400")


# ---------------------------------------------------------------------------
# Page: Report
# ---------------------------------------------------------------------------


def _report_base_dir() -> Path:
    """Where the newest analysis results live.

    ``cache/`` first, so a local run behaves exactly as before. If it has no
    profile, fall back to the newest pulled-down Kaggle artifact directory that
    does -- otherwise a run that finished on Kaggle looks like it produced
    nothing, because its outputs sit under ``cache/kaggle/<owner>_<kernel>/``.
    """
    if (Path("cache") / "company_profile.json").exists():
        return Path("cache")
    kdir = Path("cache") / "kaggle"
    if kdir.is_dir():
        candidates = [
            c for c in kdir.iterdir() if c.is_dir() and (c / "company_profile.json").exists()
        ]
        if candidates:
            candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            return candidates[0]
    return Path("cache")


def render_report():
    """Report viewer with tabs including interactive plotly dashboard."""
    ui.label("Analysis Report").classes("text-2xl font-bold")

    # Results from a local run, or the newest Kaggle run that has one.
    base_dir = _report_base_dir()
    report_dir = base_dir / "report"
    profile_path = base_dir / "company_profile.json"
    if base_dir != Path("cache"):
        ui.label(f"Showing results from Kaggle run: {base_dir.name}").classes(
            "text-sm text-gray-400"
        )

    # Find the best available markdown report
    report_path = None
    for candidate in [
        report_dir / "premium_report.md",
        report_dir / "pro_report.md",
        report_dir / "basic_report.md",
    ]:
        if candidate.exists():
            report_path = candidate
            break

    # Enhanced output paths
    pdf_path = report_dir / "report.pdf"
    tearsheet_path = report_dir / "tearsheet.html"
    interactive_path = report_dir / "interactive_dashboard.html"

    if report_path is None and not interactive_path.exists():
        ui.label("No report available. Run an analysis first.").classes("text-gray-400 mt-4")
        return

    # Build tabs -- add Interactive tab when plotly dashboard exists
    with ui.tabs().classes("w-full") as tabs:
        tab_summary = ui.tab("Summary")
        if interactive_path.exists():
            tab_interactive = ui.tab("Interactive")
        tab_charts = ui.tab("Charts")
        tab_full = ui.tab("Full Report")
        if tearsheet_path.exists():
            tab_tearsheet = ui.tab("Tearsheet")

    with ui.tab_panels(tabs, value=tab_summary).classes("w-full"):
        with ui.tab_panel(tab_summary):
            # Load profile for summary
            if profile_path.exists():
                try:
                    profile = json.loads(profile_path.read_text())
                    identity = profile.get("identity", {})
                    ui.label(
                        f"{identity.get('name', '?')} ({identity.get('ticker', '?')})"
                    ).classes("text-xl font-bold")

                    current = profile.get("current_state", {})
                    if current.get("available"):
                        ui.label("Current Financial Snapshot").classes("text-lg mt-4")
                        with ui.row().classes("gap-4 flex-wrap"):
                            for tier_name, tier_data in [
                                ("Liquidity", current.get("tier1_liquidity", {})),
                                ("Solvency", current.get("tier2_solvency", {})),
                                ("Stability", current.get("tier3_stability", {})),
                                ("Profitability", current.get("tier4_profitability", {})),
                                ("Growth", current.get("tier5_growth", {})),
                            ]:
                                with ui.card().classes("p-3 min-w-40"):
                                    ui.label(tier_name).classes("font-bold text-sm")
                                    for k, v in list(tier_data.items())[:4]:
                                        if v is not None:
                                            ui.label(
                                                f"{k}: {v:,.2f}"
                                                if isinstance(v, float)
                                                else f"{k}: {v}"
                                            ).classes("text-xs text-gray-400")

                    # Key results summary cards
                    survival = profile.get("survival", {})
                    mc = profile.get("monte_carlo", {})
                    fh = profile.get("financial_health", {})
                    pos = profile.get("position_signal", {})

                    ui.label("Key Results").classes("text-lg mt-4")
                    with ui.row().classes("gap-4 flex-wrap"):
                        if fh.get("latest_composite") is not None:
                            _card(
                                "Health Score",
                                f"{fh['latest_composite']:.0f}/100",
                                fh.get("latest_label", ""),
                                "favorite",
                            )
                        if mc.get("survival_probability_mean"):
                            _card(
                                "Survival", f"{mc['survival_probability_mean']:.0%}", "", "shield"
                            )
                        _card("Regime", survival.get("survival_regime", "unknown"), "", "timeline")
                        if pos.get("available"):
                            _card(
                                "Signal",
                                f"{pos.get('signal', 0):+.2f} ({pos.get('label', 'hold').upper()})",
                                "",
                                "trending_up",
                            )

                    # USS + regime shift + diagnostics
                    uss = profile.get("unified_survival_system", {})
                    shifts = profile.get("predicted_regime_shifts", {})
                    diag = profile.get("model_diagnostics", {})
                    mf = profile.get("multi_frequency", {})
                    sig = profile.get("signal_ic", {})

                    _extra_cards = []
                    if uss.get("available"):
                        _extra_cards.append(
                            (
                                "USS Regime",
                                uss.get("current_regime", "?").replace("_", " ").title(),
                                "",
                                "shield",
                            )
                        )
                    if shifts.get("available"):
                        _extra_cards.append(
                            (
                                "P(Exit 21d)",
                                f"{shifts.get('prob_exit_21d', 0):.0%}",
                                "",
                                "swap_horiz",
                            )
                        )
                    if diag.get("available"):
                        _extra_cards.append(
                            (
                                "Models OK",
                                f"{diag.get('n_models_on_track', 0)}/{diag.get('n_models_assessed', 0)}",
                                "",
                                "verified",
                            )
                        )
                    if mf.get("available"):
                        _rc = mf.get("regime_consensus", {})
                        _extra_cards.append(
                            (
                                "Freq Consensus",
                                _rc.get("consensus_regime", "?"),
                                f"{_rc.get('agreement_ratio', 0):.0%}",
                                "merge_type",
                            )
                        )
                    if sig.get("available"):
                        _extra_cards.append(
                            (
                                "Best Signal",
                                sig.get("best_signal", "?"),
                                f"IC={sig.get('best_ic', 0):.4f}",
                                "trending_up",
                            )
                        )

                    # Forward signals from Gap 1/3/4
                    _opt_s = profile.get("options_signals", {})
                    _ca_s = profile.get("cross_asset_signals", {})
                    _ev_s = profile.get("event_calendar_signals", {})
                    if _opt_s.get("available"):
                        _pcr_v = _opt_s.get("put_call_ratio")
                        _sc = sum(
                            [
                                1 if _pcr_v is not None and _pcr_v > 1.0 else 0,
                                1 if (_opt_s.get("risk_reversal_25d") or 0) < -0.02 else 0,
                                1 if (_opt_s.get("variance_risk_premium") or 0) > 0.05 else 0,
                            ]
                        )
                        _b = "RISK OFF" if _sc >= 2 else "RISK ON" if _sc == 0 else "NEUTRAL"
                        _extra_cards.append(
                            ("Options", _b, f"PCR={_pcr_v:.2f}" if _pcr_v else "", "show_chart")
                        )
                    if _ca_s.get("available"):
                        _rk = _ca_s.get("sector_rank_12m")
                        _extra_cards.append(
                            ("Sector Rank", f"#{_rk}/11" if _rk else "N/A", "", "leaderboard")
                        )
                    if _ev_s.get("available"):
                        _dn = _ev_s.get("days_to_next_event")
                        _extra_cards.append(
                            ("Next Event", f"{int(_dn)}d" if _dn else "N/A", "", "event")
                        )

                    if _extra_cards:
                        ui.label("Advanced Analytics").classes("text-lg mt-4")
                        with ui.row().classes("gap-4 flex-wrap"):
                            for title, value, sub, icon in _extra_cards:
                                _card(title, value, sub, icon)

                except Exception as exc:
                    logger.debug("Advanced-analytics cards render failed (optional): %s", exc)

        # Interactive plotly dashboard tab (embedded via iframe)
        if interactive_path.exists():
            with ui.tab_panel(tab_interactive):
                ui.label("Interactive Financial Dashboard").classes("text-lg font-bold")
                ui.label("Zoom, pan, and hover over charts for details.").classes(
                    "text-sm text-gray-400 mb-2"
                )
                # Serve the HTML file and embed via iframe
                _mount_static("/report_assets", report_dir)
                ui.html(
                    '<iframe src="/report_assets/interactive_dashboard.html" '
                    'style="width:100%; height:800px; border:none; border-radius:8px;"></iframe>'
                )

        with ui.tab_panel(tab_charts):
            # Candlestick chart (from DearPyGui GPU chart concept)
            render_candlestick_chart()

            ui.separator()

            # Meter gauges (from ttkbootstrap Meter concept) + Radar (from DearPyGui)
            with ui.row().classes("gap-4 mt-4 items-start"):
                try:
                    profile = json.loads(profile_path.read_text()) if profile_path.exists() else {}
                    fh = profile.get("financial_health", {})
                    mc = profile.get("monte_carlo", {})

                    # Health score meter
                    composite = fh.get("latest_composite", 0)
                    if composite:
                        render_meter("Health", float(composite), 100)

                    # Survival probability meter
                    surv_prob = mc.get("survival_probability_mean", 0)
                    if surv_prob:
                        render_meter("Survival", float(surv_prob) * 100, 100, suffix="%")

                    # Altman Z-Score meter
                    altman = fh.get("altman_z", {})
                    z_score = altman.get("latest_z_score")
                    if z_score is not None:
                        render_meter("Z-Score", float(z_score), 5.0)

                except Exception as exc:
                    logger.debug("Survival/Altman meters render failed (optional): %s", exc)

                # 5-tier radar chart (from DearPyGui polar plot concept)
                render_radar_chart()

            # Show mplfinance enhanced charts if available
            chart_dir = report_dir / "charts"
            if chart_dir.exists():
                enhanced_charts = list(chart_dir.glob("*.png"))
                if enhanced_charts:
                    ui.separator()
                    ui.label("Enhanced Charts (mplfinance)").classes("text-lg font-bold mt-4")
                    _mount_static("/chart_assets", chart_dir)
                    for chart_file in enhanced_charts:
                        title = chart_file.stem.replace("_", " ").title()
                        ui.label(title).classes("text-sm text-gray-400 mt-2")
                        ui.image(f"/chart_assets/{chart_file.name}").classes("w-full max-w-4xl")

        with ui.tab_panel(tab_full):
            if report_path and report_path.exists():
                try:
                    md_text = report_path.read_text(encoding="utf-8")
                    ui.markdown(md_text).classes("w-full")
                except Exception as exc:
                    ui.label(f"Error loading report: {exc}").classes("text-red-400")
            else:
                ui.label("No markdown report available.").classes("text-gray-400")

        # Quantstats tearsheet tab (embedded via iframe)
        if tearsheet_path.exists():
            with ui.tab_panel(tab_tearsheet):
                ui.label("Performance Tearsheet (quantstats)").classes("text-lg font-bold")
                ui.label(
                    "40+ performance metrics: Sharpe, Sortino, max drawdown, rolling returns, and more."
                ).classes("text-sm text-gray-400 mb-2")
                _mount_static("/report_assets", report_dir)
                ui.html(
                    '<iframe src="/report_assets/tearsheet.html" '
                    'style="width:100%; height:800px; border:none; border-radius:8px; background:white;"></iframe>'
                )

    # Download buttons (at the bottom of the Report page)
    ui.separator()
    ui.label("Downloads").classes("text-lg font-bold mt-4")
    with ui.row().classes("gap-2 mt-2"):
        # PDF download (fpdf2 branded PDF)
        if pdf_path.exists():
            size_kb = pdf_path.stat().st_size / 1024
            ui.button(
                f"Download PDF ({size_kb:.0f} KB)",
                icon="picture_as_pdf",
                on_click=lambda: ui.download(str(pdf_path)),
            ).classes("bg-monokai-card text-white")

        # Markdown download
        if report_path and report_path.exists():
            ui.button(
                "Download Markdown",
                icon="description",
                on_click=lambda: ui.download(str(report_path)),
            ).classes("bg-monokai-purple text-white")

        # Interactive dashboard download
        if interactive_path.exists():
            size_kb = interactive_path.stat().st_size / 1024
            ui.button(
                f"Download Interactive HTML ({size_kb:.0f} KB)",
                icon="web",
                on_click=lambda: ui.download(str(interactive_path)),
            ).classes("bg-monokai-purple text-white")

        # Tearsheet download
        if tearsheet_path.exists():
            size_kb = tearsheet_path.stat().st_size / 1024
            ui.button(
                f"Download Tearsheet ({size_kb:.0f} KB)",
                icon="analytics",
                on_click=lambda: ui.download(str(tearsheet_path)),
            ).classes("bg-monokai-surface text-white")

        # JSON profile download
        if profile_path.exists():
            ui.button(
                "Download JSON Profile",
                icon="data_object",
                on_click=lambda: ui.download(str(profile_path)),
            ).classes("bg-monokai-surface text-white")


# ---------------------------------------------------------------------------
# Page: Health Monitor
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Page: Scoring Weights
# ---------------------------------------------------------------------------


def render_scoring_weights():
    """Scoring weights panel -- view and edit all tweakable model parameters."""
    from operator1.scoring_weights import (
        get_scoring_weights,
        reload_scoring_weights,
        save_scoring_weights,
    )

    ui.label("Scoring Weights").classes("text-2xl font-bold")
    ui.label(
        "All tweakable model parameters in one place. "
        "Edit values and click Save to update config/scoring_weights.yml."
    ).classes("text-gray-400 mb-4")

    sw = get_scoring_weights()

    # Status bar
    status_label = ui.label("").classes("text-sm mb-4")
    config_path = Path("config/scoring_weights.yml")
    if config_path.exists():
        import os

        mtime = os.path.getmtime(config_path)
        from datetime import datetime

        mtime_str = datetime.fromtimestamp(mtime, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
        status_label.text = f"Loaded from config/scoring_weights.yml (last modified: {mtime_str})"
        status_label.classes(replace="text-sm mb-4 monokai-green")
    else:
        status_label.text = "Config file not found -- using defaults"
        status_label.classes(replace="text-sm mb-4 monokai-coral")

    # Container for all weight sections
    weight_inputs: dict[str, Any] = {}

    with ui.tabs().classes("w-full") as weight_tabs:
        wt_survival = ui.tab("Survival", icon="warning")
        wt_hierarchy = ui.tab("Hierarchy", icon="layers")
        wt_fh = ui.tab("Financial Health", icon="assessment")
        wt_conflict = ui.tab("Conflict", icon="public")
        wt_vanity = ui.tab("Vanity", icon="trending_down")
        wt_planes = ui.tab("Plane Weights", icon="category")
        wt_graph = ui.tab("Graph Risk", icon="hub")
        wt_mc = ui.tab("Monte Carlo", icon="casino")
        wt_ensemble = ui.tab("Ensemble", icon="merge_type")
        wt_conformal = ui.tab("Conformal", icon="show_chart")
        wt_freq = ui.tab("Frequency", icon="speed")
        wt_uss = ui.tab("USS", icon="shield")
        wt_fuzzy = ui.tab("Fuzzy Prot.", icon="security")
        wt_mc_surv = ui.tab("MC Overrides", icon="emergency")
        wt_affinity = ui.tab("Affinity", icon="auto_graph")

    with ui.tab_panels(weight_tabs, value=wt_survival).classes("w-full"):
        # --- Survival Thresholds ---
        with ui.tab_panel(wt_survival):
            ui.label("Survival Mode Thresholds").classes("text-lg font-bold mb-2")
            ui.label("Company enters survival mode when ANY threshold is breached.").classes(
                "text-gray-400 text-sm mb-3"
            )
            thresholds = sw.get("survival_thresholds", {})
            _thresh_desc = {
                "current_ratio": ("Current Ratio <", "Liquidity crisis"),
                "debt_to_equity": ("Debt/Equity >", "Leverage crisis"),
                "fcf_yield": ("FCF Yield <", "Cash burn"),
                "drawdown_252d": ("Drawdown 252d <", "Market crash"),
                "conflict_intensity": ("Conflict Intensity >", "Geopolitical crisis"),
                "inst_flow_momentum": ("Inst. Flow Momentum <", "Institutional exodus"),
            }
            for key, default in [
                ("current_ratio", 1.0),
                ("debt_to_equity", 3.0),
                ("fcf_yield", 0.0),
                ("drawdown_252d", -0.40),
                ("conflict_intensity", 0.70),
                ("inst_flow_momentum", -0.15),
            ]:
                desc = _thresh_desc.get(key, (key, ""))
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(f"{desc[0]}").classes("w-48 text-sm")
                    inp = ui.number(
                        value=thresholds.get(key, default),
                        step=0.05,
                        format="%.3f",
                    ).classes("w-32")
                    ui.label(desc[1]).classes("text-xs text-gray-500")
                    weight_inputs[f"survival_thresholds.{key}"] = inp

            ui.separator().classes("my-4")
            ui.label("Survival Probability Blend").classes("text-md font-bold mb-2")
            blend = sw.get("survival_blend", {})
            _blend_adaptive = {"active": blend.get("use_adaptive", True)}
            ui.switch(
                "Use adaptive blend (inverse-variance, Cochrane 1954)",
                value=_blend_adaptive["active"],
                on_change=lambda e: _blend_adaptive.update({"active": e.value}),
            ).classes("mb-2")
            ui.label(
                "When adaptive is ON, these values are initial defaults only -- the pipeline recalibrates from data."
            ).classes("text-xs text-gray-500 mb-2")
            with ui.row().classes("items-center gap-4"):
                ui.label("Sigmoid weight").classes("w-48 text-sm")
                inp_sig = ui.number(
                    value=blend.get("sigmoid_weight", 0.4), step=0.05, format="%.2f"
                ).classes("w-32")
                weight_inputs["survival_blend.sigmoid_weight"] = inp_sig
            with ui.row().classes("items-center gap-4"):
                ui.label("Cox PH weight").classes("w-48 text-sm")
                inp_cox = ui.number(
                    value=blend.get("cox_weight", 0.6), step=0.05, format="%.2f"
                ).classes("w-32")
                weight_inputs["survival_blend.cox_weight"] = inp_cox

        # --- Hierarchy Weights ---
        with ui.tab_panel(wt_hierarchy):
            ui.label("Hierarchy Tier Weights").classes("text-lg font-bold mb-2")
            ui.label(
                "Per-regime weights for 5 tiers (Liquidity, Solvency, Stability, Profitability, Growth)."
            ).classes("text-gray-400 text-sm mb-3")
            hw = sw.get("hierarchy_weights", {})
            tier_names = [
                "T1 Liquidity",
                "T2 Solvency",
                "T3 Stability",
                "T4 Profitability",
                "T5 Growth",
            ]
            for regime in ["normal", "company_survival", "modified_survival", "extreme_survival"]:
                ui.label(regime.replace("_", " ").title()).classes(
                    "text-md font-bold mt-3 mb-1 monokai-purple"
                )
                vals = hw.get(regime, [20, 20, 20, 20, 20])
                with ui.row().classes("gap-3"):
                    for i, tname in enumerate(tier_names):
                        with ui.column().classes("items-center"):
                            ui.label(tname).classes("text-xs text-gray-400")
                            inp = ui.number(
                                value=vals[i] if i < len(vals) else 20,
                                step=1,
                                format="%.0f",
                            ).classes("w-20")
                            weight_inputs[f"hierarchy_weights.{regime}.{i}"] = inp

        # --- Financial Health ---
        with ui.tab_panel(wt_fh):
            ui.label("Financial Health Scoring").classes("text-lg font-bold mb-2")
            fh = sw.get("financial_health", {})
            for key, default, label in [
                ("altman_safe_zone", 2.99, "Altman Z safe zone (above)"),
                ("altman_distress_zone", 1.81, "Altman Z distress zone (below)"),
                ("beneish_threshold", -2.22, "Beneish M threshold (above = manipulator)"),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-64 text-sm")
                    inp = ui.number(value=fh.get(key, default), step=0.01, format="%.2f").classes(
                        "w-32"
                    )
                    weight_inputs[f"financial_health.{key}"] = inp

        # --- Conflict ---
        with ui.tab_panel(wt_conflict):
            ui.label("Conflict Risk Weights").classes("text-lg font-bold mb-2")
            ui.label(
                "Component weights for conflict intensity formula (should sum to 1.0)."
            ).classes("text-gray-400 text-sm mb-3")
            cw = sw.get("conflict_weights", {})
            for key, default, label in [
                ("event_score", 0.40, "Event score (UCDP armed conflict events)"),
                ("fatality_score", 0.20, "Fatality score (conflict deaths)"),
                ("flag_score", 0.25, "Flag score (WB FCS + sanctions + wars)"),
                ("news_score", 0.15, "News score (GDELT real-time)"),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-64 text-sm")
                    inp = ui.number(value=cw.get(key, default), step=0.05, format="%.2f").classes(
                        "w-32"
                    )
                    weight_inputs[f"conflict_weights.{key}"] = inp

        # --- Vanity ---
        with ui.tab_panel(wt_vanity):
            ui.label("Vanity Component Weights").classes("text-lg font-bold mb-2")
            ui.label("Capital allocation quality scoring (should sum to 1.0).").classes(
                "text-gray-400 text-sm mb-3"
            )
            vw = sw.get("vanity_weights", {})
            for key, default, label in [
                ("rnd_mismatch", 0.15, "R&D Mismatch"),
                ("sga_bloat", 0.25, "SGA Bloat"),
                ("capital_misallocation", 0.30, "Capital Misallocation"),
                ("competitive_decay", 0.15, "Competitive Decay"),
                ("sentiment_gap", 0.15, "Sentiment Gap"),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-48 text-sm")
                    inp = ui.number(value=vw.get(key, default), step=0.05, format="%.2f").classes(
                        "w-32"
                    )
                    weight_inputs[f"vanity_weights.{key}"] = inp

        # --- Plane Weights ---
        with ui.tab_panel(wt_planes):
            ui.label("Plane-Aware Model Weight Adjustments").classes("text-lg font-bold mb-2")
            ui.label("Multipliers on base weight of 1.0 per economic plane.").classes(
                "text-gray-400 text-sm mb-3"
            )
            pw = sw.get("plane_weights", {})
            models = [
                "forecasting",
                "monte_carlo",
                "transformer",
                "cycle_decomposition",
                "pattern_detector",
                "copula",
                "particle_filter",
                "dtw_analogs",
                "granger_causality",
                "transfer_entropy",
            ]
            for plane in ["supply", "manufacturing", "consumption", "logistics", "finance"]:
                ui.label(plane.title()).classes("text-md font-bold mt-3 mb-1 monokai-purple")
                plane_vals = pw.get(plane, {})
                with ui.row().classes("flex-wrap gap-3"):
                    for model in models:
                        with ui.column().classes("items-center"):
                            ui.label(model.replace("_", " ").title()[:12]).classes(
                                "text-xs text-gray-400"
                            )
                            inp = ui.number(
                                value=plane_vals.get(model, 1.0),
                                step=0.1,
                                format="%.1f",
                            ).classes("w-16")
                            weight_inputs[f"plane_weights.{plane}.{model}"] = inp

        # --- Graph Risk ---
        with ui.tab_panel(wt_graph):
            ui.label("Graph Risk Edge Weights").classes("text-lg font-bold mb-2")
            ui.label("Higher weight = stronger contagion channel.").classes(
                "text-gray-400 text-sm mb-3"
            )
            gw = sw.get("graph_edge_weights", {})
            for key, default, label in [
                ("parent_companies", 2.8, "Parent companies"),
                ("subsidiaries", 2.3, "Subsidiaries"),
                ("suppliers", 1.2, "Suppliers"),
                ("financial_institutions", 1.3, "Financial institutions"),
                ("customers", 1.1, "Customers"),
                ("competitors", 1.0, "Competitors"),
                ("logistics", 0.8, "Logistics"),
                ("regulators", 0.5, "Regulators"),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-48 text-sm")
                    inp = ui.number(value=gw.get(key, default), step=0.1, format="%.1f").classes(
                        "w-32"
                    )
                    weight_inputs[f"graph_edge_weights.{key}"] = inp

        # --- Monte Carlo ---
        with ui.tab_panel(wt_mc):
            ui.label("Monte Carlo Parameters").classes("text-lg font-bold mb-2")
            mc = sw.get("monte_carlo", {})
            _mc_adaptive = {"active": mc.get("use_adaptive", True)}
            ui.switch(
                "Use adaptive MC (precision-targeted path count, Glasserman 2003)",
                value=_mc_adaptive["active"],
                on_change=lambda e: _mc_adaptive.update({"active": e.value}),
            ).classes("mb-2")
            ui.label(
                "When adaptive is ON, n_paths and importance_tilt are computed from data precision requirements."
            ).classes("text-xs text-gray-500 mb-2")
            for key, default, label, step in [
                ("n_paths", 10000, "Number of simulation paths", 1000),
                ("importance_tilt", 1.5, "Importance sampling tilt", 0.1),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-48 text-sm")
                    inp = ui.number(value=mc.get(key, default), step=step).classes("w-32")
                    weight_inputs[f"monte_carlo.{key}"] = inp

            ui.separator().classes("my-3")
            ui.label("Scenario Engine (USS)").classes("text-md font-bold mb-2")
            se = sw.get("scenario_engine", {})
            for scenario in ["orderly", "muddle_through", "catastrophic"]:
                sc = se.get(scenario, {})
                ui.label(scenario.replace("_", " ").title()).classes(
                    "text-sm font-bold mt-2 monokai-purple"
                )
                with ui.row().classes("gap-3"):
                    for key, default, label in [
                        ("revenue_shift", 0.0, "Revenue shift"),
                        ("daily_drift", 0.0, "Daily drift"),
                    ]:
                        with ui.column().classes("items-center"):
                            ui.label(label).classes("text-xs text-gray-400")
                            inp = ui.number(
                                value=sc.get(key, default), step=0.01, format="%.3f"
                            ).classes("w-24")
                            weight_inputs[f"scenario_engine.{scenario}.{key}"] = inp

        # --- Ensemble ---
        with ui.tab_panel(wt_ensemble):
            ui.label("Ensemble Aggregation").classes("text-lg font-bold mb-2")
            ens = sw.get("ensemble", {})
            for key, default, label, step, fmt in [
                ("z_score_90", 1.645, "Z-score (90% CI)", 0.01, "%.3f"),
                ("survival_risk_multiplier", 2.0, "Survival risk multiplier", 0.1, "%.1f"),
                ("transition_blend_halflife", 21, "Transition blend halflife (days)", 1, "%.0f"),
                ("fixed_share_parameter", 0.05, "FixedShare share parameter", 0.01, "%.3f"),
                ("fixed_share_eta", 0.1, "FixedShare learning rate (eta)", 0.01, "%.3f"),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-56 text-sm")
                    inp = ui.number(value=ens.get(key, default), step=step, format=fmt).classes(
                        "w-32"
                    )
                    weight_inputs[f"ensemble.{key}"] = inp

        # --- Conformal ---
        with ui.tab_panel(wt_conformal):
            ui.label("Conformal Prediction PID").classes("text-lg font-bold mb-2")
            conf = sw.get("conformal", {})
            _conf_adaptive = {"active": conf.get("use_adaptive_pid", True)}
            ui.switch(
                "Use adaptive PID gains (Dahlin tuning from error ACF half-life)",
                value=_conf_adaptive["active"],
                on_change=lambda e: _conf_adaptive.update({"active": e.value}),
            ).classes("mb-2")
            ui.label(
                "When adaptive is ON, PID gains (Kp/Ki/Kd) are derived from data. Target coverage is always tweakable."
            ).classes("text-xs text-gray-500 mb-2")
            for key, default, label in [
                ("target_coverage", 0.90, "Target coverage"),
                ("pid_kp", 0.01, "PID Kp (proportional)"),
                ("pid_ki", 0.001, "PID Ki (integral)"),
                ("pid_kd", 0.005, "PID Kd (derivative)"),
                ("copula_tail_amplification", 0.5, "Copula tail amplification"),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-48 text-sm")
                    inp = ui.number(
                        value=conf.get(key, default), step=0.001, format="%.4f"
                    ).classes("w-32")
                    weight_inputs[f"conformal.{key}"] = inp

        # --- Frequency Fusion ---
        with ui.tab_panel(wt_freq):
            ui.label("Frequency Fusion Horizon Weights").classes("text-lg font-bold mb-2")
            ui.label("Contribution of each frequency to each prediction horizon.").classes(
                "text-gray-400 text-sm mb-3"
            )
            ff = sw.get("frequency_fusion", {})
            freq_labels = ["D", "W", "M", "Q", "A"]
            for horizon in ["1d", "5d", "1w", "21d", "1m", "3m", "6m", "1y", "2y"]:
                hw_data = ff.get(horizon, {})
                ui.label(horizon).classes("text-sm font-bold mt-2 monokai-purple")
                with ui.row().classes("gap-3"):
                    for freq in freq_labels:
                        val = hw_data.get(freq, 0.0)
                        if val > 0 or freq in hw_data:
                            with ui.column().classes("items-center"):
                                ui.label(freq).classes("text-xs text-gray-400")
                                inp = ui.number(value=val, step=0.05, format="%.2f").classes("w-16")
                                weight_inputs[f"frequency_fusion.{horizon}.{freq}"] = inp

        # --- USS ---
        with ui.tab_panel(wt_uss):
            ui.label("USS Dimension Parameters").classes("text-lg font-bold mb-2")
            ui.label("Model switching parameters per survival regime.").classes(
                "text-gray-400 text-sm mb-3"
            )
            uss_ms = sw.get("uss_model_switching", {})
            for regime in ["normal", "company_survival", "extreme_survival"]:
                params = uss_ms.get(regime, {})
                ui.label(regime.replace("_", " ").title()).classes(
                    "text-md font-bold mt-3 mb-1 monokai-purple"
                )
                with ui.row().classes("gap-3"):
                    for key, default, label in [
                        ("kalman_noise_mult", 1.0, "Kalman noise"),
                        ("lstm_lookback", 60, "LSTM lookback"),
                        ("mc_paths", 10000, "MC paths"),
                        ("tree_max_depth", 10, "Tree depth"),
                    ]:
                        with ui.column().classes("items-center"):
                            ui.label(label).classes("text-xs text-gray-400")
                            inp = ui.number(value=params.get(key, default), step=1).classes("w-24")
                            weight_inputs[f"uss_model_switching.{regime}.{key}"] = inp

        # --- Fuzzy Protection ---
        with ui.tab_panel(wt_fuzzy):
            ui.label("Fuzzy Protection Parameters").classes("text-lg font-bold mb-2")
            ui.label("Sector strategicness membership and defuzzification settings.").classes(
                "text-gray-400 text-sm mb-3"
            )
            fp = sw.get("fuzzy_protection", {})
            for key, default, label in [
                ("sector_high_threshold", 0.7, "Sector high threshold"),
                ("sector_medium_threshold", 0.4, "Sector medium threshold"),
                ("economic_significance_cap", 0.01, "Economic significance cap (mkt_cap/GDP)"),
                ("policy_responsiveness_window", 252, "Policy responsiveness window (days)"),
                ("defuzzification_method", "centroid", "Defuzzification method"),
            ]:
                with ui.row().classes("items-center gap-4 mb-2"):
                    ui.label(label).classes("w-64 text-sm")
                    if isinstance(default, str):
                        inp = ui.input(value=fp.get(key, default)).classes("w-32")
                    else:
                        inp = ui.number(
                            value=fp.get(key, default), step=0.01, format="%.3f"
                        ).classes("w-32")
                    weight_inputs[f"fuzzy_protection.{key}"] = inp

        # --- MC Survival Overrides ---
        with ui.tab_panel(wt_mc_surv):
            ui.label("Monte Carlo Survival Overrides").classes("text-lg font-bold mb-2")
            ui.label("Per-regime MC parameter overrides (paths, tilt, horizons).").classes(
                "text-gray-400 text-sm mb-3"
            )
            mc_ov = sw.get("monte_carlo_survival_overrides", {})
            for regime in ["company_survival", "extreme_survival"]:
                params = mc_ov.get(regime, {})
                ui.label(regime.replace("_", " ").title()).classes(
                    "text-md font-bold mt-3 mb-1 monokai-purple"
                )
                with ui.row().classes("gap-3"):
                    for key, default, label in [
                        ("n_paths", 20000, "MC paths"),
                        ("importance_tilt", 2.0, "Importance tilt"),
                    ]:
                        with ui.column().classes("items-center"):
                            ui.label(label).classes("text-xs text-gray-400")
                            inp = ui.number(
                                value=params.get(key, default), step=1 if key == "n_paths" else 0.1
                            ).classes("w-24")
                            weight_inputs[f"monte_carlo_survival_overrides.{regime}.{key}"] = inp

        # --- Model Regime Affinity ---
        with ui.tab_panel(wt_affinity):
            ui.label("Model Regime Affinity Weights").classes("text-lg font-bold mb-2")
            ui.label("Per-model weight multiplier by regime (1.0 = neutral).").classes(
                "text-gray-400 text-sm mb-3"
            )
            mra = sw.get("model_regime_affinity", {})
            models = ["kalman", "garch", "var", "lstm", "tree", "baseline"]
            for regime in ["normal", "company_survival", "extreme_survival"]:
                regime_vals = mra.get(regime, {})
                ui.label(regime.replace("_", " ").title()).classes(
                    "text-md font-bold mt-3 mb-1 monokai-purple"
                )
                with ui.row().classes("gap-3"):
                    for model in models:
                        with ui.column().classes("items-center"):
                            ui.label(model.title()[:8]).classes("text-xs text-gray-400")
                            inp = ui.number(
                                value=regime_vals.get(model, 1.0), step=0.1, format="%.1f"
                            ).classes("w-16")
                            weight_inputs[f"model_regime_affinity.{regime}.{model}"] = inp

    # --- Save / Reset buttons ---
    ui.separator().classes("my-4")

    save_status = ui.label("").classes("text-sm")

    def _collect_and_save():
        """Collect all input values and save to YAML."""
        updated = get_scoring_weights().copy()

        for dotted_key, inp in weight_inputs.items():
            parts = dotted_key.split(".")
            val = inp.value
            if val is None:
                continue

            # Navigate to the right nested dict
            current = updated
            for part in parts[:-1]:
                if part not in current:
                    current[part] = {}
                current = current[part]

            last_key = parts[-1]

            # Handle hierarchy_weights which are lists indexed by position
            if "hierarchy_weights" in dotted_key and last_key.isdigit():
                idx = int(last_key)
                regime_key = parts[-2]
                if regime_key not in updated.get("hierarchy_weights", {}):
                    updated.setdefault("hierarchy_weights", {})[regime_key] = [20, 20, 20, 20, 20]
                lst = updated["hierarchy_weights"][regime_key]
                while len(lst) <= idx:
                    lst.append(20)
                lst[idx] = int(val)
                continue

            # Handle frequency_fusion which has nested freq keys
            if "frequency_fusion" in dotted_key and len(parts) == 3:
                horizon = parts[1]
                freq = parts[2]
                updated.setdefault("frequency_fusion", {}).setdefault(horizon, {})[freq] = float(
                    val
                )
                continue

            # Handle plane_weights which are 3-deep
            if "plane_weights" in dotted_key and len(parts) == 3:
                plane = parts[1]
                model = parts[2]
                updated.setdefault("plane_weights", {}).setdefault(plane, {})[model] = float(val)
                continue

            # Handle uss_model_switching which are 3-deep
            if "uss_model_switching" in dotted_key and len(parts) == 3:
                regime = parts[1]
                param = parts[2]
                updated.setdefault("uss_model_switching", {}).setdefault(regime, {})[param] = (
                    int(val)
                    if param in ("lstm_lookback", "mc_paths", "tree_max_depth")
                    else float(val)
                )
                continue

            # Handle scenario_engine which are 3-deep
            if "scenario_engine" in dotted_key and len(parts) == 3:
                scenario = parts[1]
                param = parts[2]
                updated.setdefault("scenario_engine", {}).setdefault(scenario, {})[param] = float(
                    val
                )
                continue

            # Standard 2-level nesting
            try:
                # Try int first for whole numbers
                if isinstance(val, float) and val == int(val) and last_key in ("n_paths",):
                    current[last_key] = int(val)
                else:
                    current[last_key] = float(val)
            except (TypeError, ValueError):
                current[last_key] = val

        save_scoring_weights(updated)
        reload_scoring_weights()
        save_status.text = "Saved to config/scoring_weights.yml"
        save_status.classes(replace="text-sm monokai-green")
        ui.notify("Scoring weights saved", type="positive", position="top")

    def _reset_defaults():
        """Reset to defaults by deleting cache and reloading."""
        reload_scoring_weights()
        save_status.text = "Reloaded from disk"
        save_status.classes(replace="text-sm monokai-amber")
        ui.notify(
            "Weights reloaded from disk (refresh page to see changes)", type="info", position="top"
        )

    with ui.row().classes("gap-4"):
        ui.button("Save All Weights", icon="save", on_click=_collect_and_save).props(
            "color=primary"
        )
        ui.button("Reload from Disk", icon="refresh", on_click=_reset_defaults).props(
            "color=grey outline"
        )


# ---------------------------------------------------------------------------
# Page: Health
# ---------------------------------------------------------------------------


def render_health():
    """Health monitoring dashboard."""
    ui.label("System Health").classes("text-2xl font-bold")

    health_data = {}
    health_path = Path("cache/wrapper_health.json")
    if health_path.exists():
        # A truncated or half-written health file must not take the page down;
        # the dict stays empty and the counters below fall back to defaults.
        with contextlib.suppress(Exception):
            health_data = json.loads(health_path.read_text())

    healthy = health_data.get("healthy", 0)
    degraded = health_data.get("degraded", 0)
    critical = health_data.get("critical", 0)
    total = health_data.get("total_markets", 25)
    last_check = health_data.get("last_check", "Never")

    # Overview bar
    with ui.card().classes("w-full p-4"):
        with ui.row().classes("items-center justify-between"):
            pct = (healthy / total * 100) if total > 0 else 0
            ui.label(f"{pct:.0f}% operational").classes("text-lg font-bold")
            ui.label(
                f"Last check: {last_check[:16] if len(last_check) > 16 else last_check}"
            ).classes("text-sm text-gray-400")
            with ui.row().classes("gap-2"):
                ui.button("Run Full Check", icon="refresh", on_click=_run_health_check).classes(
                    "bg-monokai-purple"
                )
                ui.button(
                    "Run Kaggle Check", icon="cloud", on_click=_run_kaggle_health_check
                ).classes("bg-monokai-teal").set_enabled(False)
                ui.switch("Kaggle Mode (disabled)", value=False).bind_value(
                    state, "kaggle_mode"
                ).classes("mt-1").set_enabled(False)
                ui.tooltip(
                    "Kaggle is switched off. Its kernel queue never dispatched this "
                    "suite (upstream issue Kaggle/kaggle-cli#1169, still open), so "
                    "verification runs on GitHub Actions instead. See "
                    "plans/kaggle-queued-is-a-known-issue.md. The code is kept "
                    "deliberately, for the model-probe paths that do work."
                )

        ui.linear_progress(value=healthy / total if total > 0 else 0).classes("mt-2")

        with ui.row().classes("gap-4 mt-2"):
            ui.badge(f"{healthy} Healthy", color="green")
            ui.badge(f"{degraded} Degraded", color="orange")
            ui.badge(f"{critical} Critical", color="red")

    # Tabs
    with ui.tabs().classes("w-full mt-4") as tabs:
        tab_all = ui.tab("All Markets")
        tab_healthy = ui.tab("Healthy")
        tab_degraded = ui.tab("Degraded")
        tab_critical = ui.tab("Critical")
        tab_kaggle = ui.tab("Kaggle Mirrors")
        tab_deps = ui.tab("Dependencies")

    with ui.tab_panels(tabs, value=tab_all).classes("w-full"):
        with ui.tab_panel(tab_all):
            markets = health_data.get("markets", {})

            if not markets:
                ui.label(
                    "No health data available. Click 'Run Full Check' to scan all 25 markets."
                ).classes("text-gray-400 mt-4")
            else:
                _render_market_table(markets)
                # R138: the per-step deep-probe detail. `health_check` records a `steps`
                # list per market (step_name/method/passed/latency_ms/detail/error) and R134
                # made it survive serialisation, but the table only renders the summary
                # columns (Pattern / Deep Probe / Drift) -- so the step detail that explains
                # WHY a market is `restructured` or `waf_blocked` was reachable and shown
                # nowhere. Collapsed behind an expansion so it does not bury the table.
                _render_probe_steps(markets)

        with ui.tab_panel(tab_healthy):
            markets = health_data.get("markets", {})
            healthy_markets = {k: v for k, v in markets.items() if v.get("status") == "healthy"}
            if not healthy_markets:
                ui.label("No healthy markets.").classes("text-gray-400 mt-4")
            else:
                _render_market_table(healthy_markets)

        with ui.tab_panel(tab_degraded):
            markets = health_data.get("markets", {})
            degraded_markets = {k: v for k, v in markets.items() if v.get("status") == "degraded"}
            if not degraded_markets:
                ui.label("No degraded markets.").classes("text-gray-400 mt-4")
            else:
                _render_market_table(degraded_markets)

        with ui.tab_panel(tab_critical):
            markets = health_data.get("markets", {})
            critical_markets = {k: v for k, v in markets.items() if v.get("status") == "critical"}
            if not critical_markets:
                ui.label("No critical markets.").classes("text-gray-400 mt-4")
            else:
                _render_market_table(critical_markets)

        with ui.tab_panel(tab_kaggle):
            markets = health_data.get("markets", {})
            # Filter for Kaggle-specific entries
            kaggle_markets = {
                k: v for k, v in markets.items() if k.startswith(("kaggle_", "br_cvm_kaggle"))
            }
            if not kaggle_markets:
                ui.label(
                    "No Kaggle mirror data available. Click 'Run Kaggle Check' to test dataset mirrors."
                ).classes("text-gray-400 mt-4")
            else:
                _render_market_table(kaggle_markets)

        with ui.tab_panel(tab_deps):
            ui.label("Dependency Status").classes("text-lg font-bold mt-4")
            for stage_name, packages in DEPENDENCY_STAGES.items():
                ok_count = sum(1 for _, p in packages if state.dep_status.get(p, False))
                total_count = len(packages)
                ui.label(f"{stage_name}").classes("font-bold mt-3")
                ui.linear_progress(value=ok_count / total_count if total_count else 0).classes(
                    "w-96"
                )

                columns = [
                    {"name": "package", "label": "Package", "field": "package"},
                    {"name": "version", "label": "Version", "field": "version"},
                    {"name": "status", "label": "Status", "field": "status"},
                ]
                rows = []
                for _, pip_name in packages:
                    ok = state.dep_status.get(pip_name, False)
                    rows.append(
                        {
                            "package": pip_name,
                            "version": state.dep_versions.get(pip_name, "?"),
                            "status": "OK" if ok else "MISSING",
                        }
                    )
                ui.table(columns=columns, rows=rows).classes("w-full mt-1")


def _render_market_table(markets: dict):
    """Render markets as a table with colored status icons."""
    columns = [
        {"name": "status_icon", "label": "Status", "field": "status_icon", "sortable": True},
        {"name": "market", "label": "Market", "field": "market", "sortable": True},
        {"name": "level", "label": "Level", "field": "level", "sortable": True},
        {"name": "latency", "label": "Latency (ms)", "field": "latency", "sortable": True},
        {"name": "pattern", "label": "Pattern", "field": "pattern", "sortable": True},
        {"name": "deep_status", "label": "Deep Probe", "field": "deep_status", "sortable": True},
        {"name": "drift", "label": "Drift", "field": "drift", "sortable": True},
    ]
    rows = []
    for mid, data in markets.items():
        status = data.get("status", "unknown")
        icons = {
            "healthy": "check_circle",
            "degraded": "warning",
            "critical": "error",
            "unknown": "help",
        }
        icon = icons.get(status, "help")

        # Extract deep probe info
        probes = data.get("probes", [])
        deep_probe = None
        for p in probes:
            if isinstance(p, dict) and p.get("level") == "L4_deep":
                deep_probe = p
                break

        pattern = deep_probe.get("pattern", "") if deep_probe else ""
        dp_status = deep_probe.get("status", "") if deep_probe else ""
        drift = "DRIFT" if deep_probe and deep_probe.get("schema_drift") else ""

        rows.append(
            {
                "status_icon": f"<span style='color: {'green' if status == 'healthy' else 'orange' if status == 'degraded' else 'red' if status == 'critical' else 'gray'};'>{icon}</span>",
                "market": mid,
                "level": data.get("level_passed", "--"),
                "latency": data.get("latency_ms", 0),
                "pattern": pattern.upper() if pattern else "-",
                "deep_status": dp_status if dp_status else "-",
                "drift": drift,
            }
        )

    ui.table(columns=columns, rows=rows, row_key="market").classes("w-full")


def _render_probe_steps(markets: dict) -> None:
    """Per-market deep-probe step detail, collapsed behind an expansion (R138).

    Reads `data["probes"][*]["steps"]`, the same payload `_health_card` renders as cards.
    Collapsed because a 25-market report carries ~6 steps each. Renders nothing when no
    market has step data, so an older report without probes looks unchanged.
    """
    rows = []
    for mid, data in sorted(markets.items()):
        for probe in data.get("probes", []) or []:
            if not isinstance(probe, dict) or probe.get("level") != "L4_deep":
                continue
            for step in probe.get("steps", []) or []:
                if not isinstance(step, dict):
                    continue
                rows.append(
                    {
                        "market": mid,
                        "step": step.get("step_name", "?"),
                        "method": step.get("method", ""),
                        "passed": "yes" if step.get("passed") else "NO",
                        "ms": step.get("latency_ms", 0),
                        "detail": (step.get("error") or step.get("detail") or "")[:120],
                    }
                )
    if not rows:
        return
    with ui.expansion(f"Deep probe steps ({len(rows)} recorded)", icon="troubleshoot").classes(
        "w-full mt-4"
    ):
        columns = [
            {"name": "market", "label": "Market", "field": "market", "sortable": True},
            {"name": "step", "label": "Step", "field": "step", "sortable": True},
            {"name": "method", "label": "Method", "field": "method", "sortable": True},
            {"name": "passed", "label": "Passed", "field": "passed", "sortable": True},
            {"name": "ms", "label": "Latency (ms)", "field": "ms", "sortable": True},
            {"name": "detail", "label": "Detail", "field": "detail"},
        ]
        ui.table(columns=columns, rows=rows, row_key="step").classes("w-full")


def _health_card(market_id: str, data: dict):
    """Single market health card with deep probe details."""
    status = data.get("status", "unknown")
    colors = {
        "healthy": "bg-green-800",
        "degraded": "bg-yellow-800",
        "critical": "bg-red-800",
        "unknown": "bg-gray-700",
    }
    color = colors.get(status, "bg-gray-700")
    level = data.get("level_passed", "--")
    latency = data.get("latency_ms", 0)
    short_id = market_id.split("_")[0].upper()

    # Extract deep probe info if available
    probes = data.get("probes", [])
    deep_probe = None
    for p in probes:
        if isinstance(p, dict) and p.get("level") == "L4_deep":
            deep_probe = p
            break

    with ui.card().classes(f"min-w-32 {color} rounded"):
        with ui.row().classes("items-center gap-2"):
            icons = {
                "healthy": "check_circle",
                "degraded": "warning",
                "critical": "error",
                "unknown": "help",
            }
            ui.icon(icons.get(status, "help")).classes("text-white")
            ui.label(short_id).classes("font-bold text-white")
            ui.label(f"{level} {latency}ms").classes("text-xs text-gray-300")

            # Pattern badge (from deep probe)
            if deep_probe:
                pattern = deep_probe.get("pattern", "")
                pattern_colors = {
                    "waf": "red",
                    "session": "orange",
                    "referer": "yellow",
                    "free_api": "green",
                    "api_key": "blue",
                }
                if pattern:
                    ui.badge(pattern.upper(), color=pattern_colors.get(pattern, "gray")).classes(
                        "text-xs"
                    )

                # Schema drift indicator
                if deep_probe.get("schema_drift"):
                    ui.badge("DRIFT", color="orange").classes("text-xs")

                # Deep probe status
                dp_status = deep_probe.get("status", "")
                dp_colors = {
                    "working": "green",
                    "restructured": "orange",
                    "down": "red",
                    "waf_blocked": "red",
                    "geo_blocked": "yellow",
                    "partial": "orange",
                }
                if dp_status and dp_status != status:
                    ui.badge(dp_status, color=dp_colors.get(dp_status, "gray")).classes("text-xs")

        # Expandable detail section
        if deep_probe and deep_probe.get("steps"):
            ui.separator()
            ui.label("Deep Probe Steps").classes("text-xs text-gray-400 mt-1")
            for step in deep_probe["steps"]:
                if isinstance(step, dict):
                    icon = "check" if step.get("passed") else "close"
                    icon_color = "text-green-400" if step.get("passed") else "text-red-400"
                    step_name = step.get("step_name", "?")
                    method = step.get("method", "")
                    detail = step.get("detail", step.get("error", ""))
                    ms = step.get("latency_ms", 0)
                    with ui.row().classes("items-center gap-1"):
                        ui.icon(icon).classes(f"text-sm {icon_color}")
                        ui.label(f"{step_name}").classes("text-xs text-gray-300")
                        ui.label(f"({method}) {ms}ms").classes("text-xs text-gray-500")
                    if detail:
                        ui.label(f"  {detail[:80]}").classes("text-xs text-gray-500 ml-4")


def _safe_notify(message: str, **kwargs) -> None:
    """``ui.notify`` that tolerates a page closed mid-task.

    A health check can run for minutes.  If the user navigates away, NiceGUI
    deletes the page's elements and the slot that ``ui.notify`` resolves from
    no longer exists; that used to raise ``RuntimeError`` inside a background
    task and print a traceback for a notification nobody could see.
    """
    with contextlib.suppress(RuntimeError):
        ui.notify(message, **kwargs)


async def _run_health_check():
    _safe_notify("Running health check on all 25 markets...", type="info")
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "operator1.monitoring.health_check",
            "--json",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        if proc.returncode == 0:
            _safe_notify("Health check complete! Refresh the page.", type="positive")
        else:
            _safe_notify("Health check failed", type="negative")
    except Exception as exc:
        _safe_notify(f"Error: {exc}", type="negative")


async def _run_kaggle_health_check():
    _safe_notify(
        "Running Kaggle health check (dataset mirrors, Cloudflare fallbacks)...", type="info"
    )
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "operator1.monitoring.health_check",
            "--json",
            "--kaggle",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await proc.communicate()
        if proc.returncode == 0:
            _safe_notify("Kaggle health check complete! Refresh the page.", type="positive")
        else:
            _safe_notify("Kaggle health check failed", type="negative")
    except Exception as exc:
        _safe_notify(f"Error: {exc}", type="negative")


# ---------------------------------------------------------------------------
# Page: Model Tests
# ---------------------------------------------------------------------------


def render_model_tests():
    """Model smoke tests -- tests all 45 analytical models (not wrappers).

    Three layers: Features (11 modules), Analysis (10 modules), Temporal (24 modules).
    Each test builds a synthetic cache and calls the model's entry point.
    """
    ui.label("Model Smoke Tests").classes("text-2xl font-bold")
    ui.label(
        "Tests all analytical models by importing them, building a synthetic cache, "
        "and calling their main entry point. This checks features, analysis, and "
        "temporal models -- wrappers are tested on the Health tab."
    ).classes("text-sm text-gray-400 mb-2")

    # Summary cards (populated after tests run)
    summary_row = ui.row().classes("gap-4 mt-2")
    progress = ui.linear_progress(value=0, show_value=False).classes("w-full hidden")
    progress_label = ui.label("").classes("text-sm text-gray-400 hidden")

    # Results area with sub-tabs per layer
    results_container = ui.column().classes("w-full mt-4")

    # Cache for last results
    _test_state: dict = {"results": [], "running": False}

    def _render_results(results: list):
        """Render test results grouped by layer."""
        results_container.clear()

        if not results:
            with results_container:
                ui.label("No test results yet. Click 'Run All Tests' to start.").classes(
                    "text-gray-400"
                )
            return

        # Count stats
        ok = sum(1 for r in results if r.status == "ok")
        fail = sum(1 for r in results if r.status == "fail")
        total_ms = sum(r.latency_ms for r in results)

        # Update summary cards
        summary_row.clear()
        with summary_row:
            _card("Total", f"{len(results)}", "models tested", "science")
            _card("Passed", f"{ok}", f"{ok}/{len(results)}", "check_circle")
            _card("Failed", f"{fail}", "need attention" if fail else "all clear", "error")
            _card("Time", f"{total_ms / 1000:.1f}s", "total runtime", "timer")

        # Group by layer
        layers = {"features": [], "analysis": [], "temporal": []}
        for r in results:
            layers.setdefault(r.layer, []).append(r)

        layer_meta = {
            "features": {
                "icon": "data_object",
                "label": "Feature Engineering",
                "desc": "11 modules -- transforms cache into model-ready features",
            },
            "analysis": {
                "icon": "analytics",
                "label": "Analysis",
                "desc": "10 modules -- survival flags, fuzzy logic, adaptive calibration",
            },
            "temporal": {
                "icon": "timeline",
                "label": "Temporal Models",
                "desc": "24 modules -- forecasting, regime detection, Monte Carlo, ML",
            },
        }

        with results_container:
            with ui.tabs().classes("w-full") as layer_tabs:
                tab_all = ui.tab("All Models")
                tab_features = ui.tab("Features")
                tab_analysis = ui.tab("Analysis")
                tab_temporal = ui.tab("Temporal")
                tab_failures = ui.tab(f"Failures ({fail})")

            with ui.tab_panels(layer_tabs, value=tab_all).classes("w-full"):
                # All models
                with ui.tab_panel(tab_all):
                    _render_results_table(results)

                # Per-layer tabs
                for layer_key, tab in [
                    ("features", tab_features),
                    ("analysis", tab_analysis),
                    ("temporal", tab_temporal),
                ]:
                    with ui.tab_panel(tab):
                        meta = layer_meta.get(layer_key, {})
                        with ui.row().classes("items-center gap-2 mb-2"):
                            ui.icon(meta.get("icon", "")).classes("text-xl monokai-purple")
                            ui.label(meta.get("label", layer_key.title())).classes(
                                "text-lg font-bold"
                            )
                        ui.label(meta.get("desc", "")).classes("text-sm text-gray-400 mb-2")

                        layer_results = layers.get(layer_key, [])
                        layer_ok = sum(1 for r in layer_results if r.status == "ok")
                        ui.linear_progress(
                            value=layer_ok / len(layer_results) if layer_results else 0,
                        ).classes("w-96 mb-2")
                        ui.label(f"{layer_ok}/{len(layer_results)} passed").classes(
                            "text-sm text-gray-400 mb-2"
                        )

                        _render_results_table(layer_results)

                # Failures only
                with ui.tab_panel(tab_failures):
                    failures = [r for r in results if r.status == "fail"]
                    if failures:
                        ui.label(f"{len(failures)} models failed:").classes(
                            "text-lg font-bold text-red-400 mb-2"
                        )
                        _render_results_table(failures)
                    else:
                        ui.label("No failures -- all models passed!").classes(
                            "text-lg monokai-green"
                        )

    def _render_results_table(results: list):
        """Render a table of test results."""
        columns = [
            {"name": "status_icon", "label": "", "field": "status_icon", "sortable": False},
            {"name": "name", "label": "Model", "field": "name", "sortable": True},
            {"name": "layer", "label": "Layer", "field": "layer", "sortable": True},
            {"name": "status", "label": "Status", "field": "status", "sortable": True},
            {"name": "latency", "label": "Time (ms)", "field": "latency", "sortable": True},
            {"name": "detail", "label": "Result / Error", "field": "detail"},
        ]
        rows = []
        for r in results:
            icon = "+" if r.status == "ok" else "X" if r.status == "fail" else "~"
            rows.append(
                {
                    "status_icon": icon,
                    "name": r.name,
                    "layer": r.layer,
                    "status": r.status.upper(),
                    "latency": r.latency_ms,
                    "detail": r.error[:100] if r.error else r.detail[:100],
                }
            )
        ui.table(columns=columns, rows=rows, row_key="name").classes("w-full")

    async def _run_all_tests():
        """Run all model smoke tests asynchronously."""
        if _test_state["running"]:
            _safe_notify("Tests already running", type="warning")
            return

        _test_state["running"] = True
        progress.classes(remove="hidden")
        progress_label.classes(remove="hidden")
        progress.value = 0
        progress_label.text = "Importing model_tests..."

        try:
            from operator1.monitoring.model_tests import (
                _IMPORT_ONLY_TESTS,
                MODEL_TESTS,
                _build_synthetic_cache,
                run_single_test,
            )

            all_names = list(MODEL_TESTS.keys()) + list(_IMPORT_ONLY_TESTS.keys())
            total = len(all_names)
            cache = _build_synthetic_cache()
            results = []

            for i, name in enumerate(all_names):
                progress_label.text = f"Testing {name} ({i + 1}/{total})..."
                progress.value = i / total

                # Run test in thread to avoid blocking UI
                import functools

                loop = asyncio.get_event_loop()
                r = await loop.run_in_executor(
                    None,
                    functools.partial(run_single_test, name, cache),
                )
                results.append(r)

                # Brief yield to let UI update
                await asyncio.sleep(0.01)

            progress.value = 1.0
            progress_label.text = (
                f"Done -- {sum(1 for r in results if r.status == 'ok')}/{total} passed"
            )

            _test_state["results"] = results
            _render_results(results)

            ok = sum(1 for r in results if r.status == "ok")
            if ok == total:
                _safe_notify(f"All {total} models passed!", type="positive")
            else:
                fail = sum(1 for r in results if r.status == "fail")
                _safe_notify(f"{ok} passed, {fail} failed out of {total}", type="warning")

        except Exception as exc:
            _safe_notify(f"Test runner error: {exc}", type="negative")
            progress_label.text = f"Error: {exc}"
        finally:
            _test_state["running"] = False

    async def _run_layer_tests(layer: str):
        """Run tests for a single layer."""
        if _test_state["running"]:
            _safe_notify("Tests already running", type="warning")
            return

        _test_state["running"] = True
        progress.classes(remove="hidden")
        progress_label.classes(remove="hidden")

        try:
            from operator1.monitoring.model_tests import (
                _IMPORT_ONLY_TESTS,
                MODEL_TESTS,
                _build_synthetic_cache,
                run_single_test,
            )

            names = [name for name, cfg in MODEL_TESTS.items() if cfg["layer"] == layer]
            if layer == "temporal":
                names += list(_IMPORT_ONLY_TESTS.keys())

            total = len(names)
            cache = _build_synthetic_cache()
            results = []

            for i, name in enumerate(names):
                progress_label.text = f"Testing {name} ({i + 1}/{total})..."
                progress.value = i / total

                import functools

                loop = asyncio.get_event_loop()
                r = await loop.run_in_executor(
                    None,
                    functools.partial(run_single_test, name, cache),
                )
                results.append(r)
                await asyncio.sleep(0.01)

            progress.value = 1.0
            progress_label.text = (
                f"Done -- {sum(1 for r in results if r.status == 'ok')}/{total} passed"
            )

            _test_state["results"] = results
            _render_results(results)

        except Exception as exc:
            _safe_notify(f"Test runner error: {exc}", type="negative")
        finally:
            _test_state["running"] = False

    # Action buttons
    with ui.row().classes("gap-2 mt-2"):
        ui.button("Run All Tests", icon="play_arrow", on_click=_run_all_tests).classes(
            "bg-monokai-purple text-white"
        )
        ui.button(
            "Features Only", icon="data_object", on_click=lambda: _run_layer_tests("features")
        ).classes("bg-monokai-surface text-white")
        ui.button(
            "Analysis Only", icon="analytics", on_click=lambda: _run_layer_tests("analysis")
        ).classes("bg-monokai-surface text-white")
        ui.button(
            "Temporal Only", icon="timeline", on_click=lambda: _run_layer_tests("temporal")
        ).classes("bg-monokai-surface text-white")

    ui.separator()

    # Render existing results or placeholder
    _render_results(_test_state["results"])


# ---------------------------------------------------------------------------
# Page: Config
# ---------------------------------------------------------------------------


def render_config():
    """Configuration page."""
    ui.label("Configuration").classes("text-2xl font-bold")
    ui.separator()

    # API Keys
    ui.label("API Keys").classes("text-lg font-bold mt-4")
    keys = state.keys or load_env_keys()

    key_names = [
        ("GEMINI_API_KEY", "Google Gemini (LLM)"),
        ("ANTHROPIC_API_KEY", "Anthropic Claude (LLM)"),
        ("OPENROUTER_API_KEY", "OpenRouter (LLM)"),
        ("EDGAR_IDENTITY", "SEC EDGAR email"),
        ("COMPANIES_HOUSE_API_KEY", "UK Companies House"),
        ("JQUANTS_API_KEY", "Japan J-Quants"),
        ("DART_API_KEY", "South Korea DART"),
        ("FRED_API_KEY", "US FRED macro"),
    ]

    for key_name, desc in key_names:
        with ui.row().classes("items-center gap-2 mt-1"):
            has_key = bool(keys.get(key_name))
            ui.icon("check_circle" if has_key else "cancel").classes(
                "text-green-400" if has_key else "text-red-400"
            )
            ui.label(f"{key_name}").classes("w-48 font-mono text-sm")
            if has_key:
                ui.label(mask_key(keys[key_name])).classes("text-sm text-gray-400 w-32")
            else:
                ui.label("Not set").classes("text-sm text-red-400 w-32")
            ui.label(desc).classes("text-xs text-gray-500")

    ui.separator()

    # Cache
    ui.label("Cache Management").classes("text-lg font-bold mt-4")
    cache_dir = Path("cache")
    if cache_dir.exists():
        total_size = sum(f.stat().st_size for f in cache_dir.rglob("*") if f.is_file())
        ui.label(f"Cache size: {total_size / 1024 / 1024:.1f} MB").classes("text-gray-400")

    def clear_cache():
        import shutil

        if cache_dir.exists():
            shutil.rmtree(cache_dir)
            cache_dir.mkdir()
        ui.notify("Cache cleared", type="positive")

    ui.button("Clear Cache", icon="delete", on_click=clear_cache).classes("bg-monokai-card mt-2")

    ui.separator()

    # About
    ui.label("About").classes("text-lg font-bold mt-4")
    ui.label(f"Python {sys.version.split()[0]}").classes("text-sm text-gray-400")
    ui.label("25 markets (10 Tier 1 + 15 Tier 2)").classes("text-sm text-gray-400")
    ui.label("Operator 1 v1.0").classes("text-sm text-gray-400")


# ---------------------------------------------------------------------------
# Feature: Candlestick chart (from DearPyGui's GPU chart concept)
# Uses ECharts which renders similar GPU-accelerated charts in browser
# ---------------------------------------------------------------------------


def render_candlestick_chart():
    """Render an OHLCV candlestick chart with volume bars and regime bands.

    Ported concept from DearPyGui's real-time candlestick plot.
    ECharts provides the same GPU-accelerated rendering in NiceGUI.
    """
    cache_dir = Path("cache")

    # Try to load OHLCV data from cache
    ohlcv_data = None
    for parquet in cache_dir.rglob("quotes.parquet"):
        try:
            import pandas as _pd

            ohlcv_data = _pd.read_parquet(parquet)
            break
        except Exception as exc:
            logger.warning(
                "%s step %r failed and was skipped: %s", __name__, "ohlcv quotes.parquet read", exc
            )

    if ohlcv_data is None or ohlcv_data.empty:
        ui.label("No OHLCV data available").classes("text-gray-400")
        return

    # Prepare candlestick data for ECharts
    df = ohlcv_data.copy()
    if "date" in df.columns:
        df["date"] = df["date"].astype(str).str[:10]
    else:
        df["date"] = df.index.astype(str).str[:10]

    # ECharts candlestick expects: [open, close, low, high]
    dates = df["date"].tolist()[-120:]  # Last 120 trading days
    candles = []
    volumes = []
    for _, row in df.tail(120).iterrows():
        o = float(row.get("open", 0))
        c = float(row.get("close", 0))
        lo = float(row.get("low", 0))
        h = float(row.get("high", 0))
        v = float(row.get("volume", 0))
        candles.append([o, c, lo, h])
        volumes.append(v)

    ui.echart(
        {
            "title": {
                "text": "Price (Last 120 Trading Days)",
                "left": "center",
                "textStyle": {"color": "#ccc"},
            },
            "tooltip": {"trigger": "axis", "axisPointer": {"type": "cross"}},
            "grid": [
                {"left": "10%", "right": "8%", "height": "50%"},
                {"left": "10%", "right": "8%", "top": "68%", "height": "16%"},
            ],
            "xAxis": [
                {"type": "category", "data": dates, "gridIndex": 0, "axisLabel": {"show": False}},
                {"type": "category", "data": dates, "gridIndex": 1},
            ],
            "yAxis": [
                {"scale": True, "gridIndex": 0, "splitArea": {"show": True}},
                {"scale": True, "gridIndex": 1, "splitNumber": 2},
            ],
            "series": [
                {
                    "type": "candlestick",
                    "data": candles,
                    "xAxisIndex": 0,
                    "yAxisIndex": 0,
                    "itemStyle": {
                        "color": "#00b894",  # up candle (Proton green)
                        "color0": "#e17055",  # down candle (Monokai coral)
                        "borderColor": "#00b894",
                        "borderColor0": "#e17055",
                    },
                },
                {
                    "type": "bar",
                    "data": volumes,
                    "xAxisIndex": 1,
                    "yAxisIndex": 1,
                    "itemStyle": {"color": "#a29bfe", "opacity": 0.5},
                },
            ],
            "backgroundColor": "transparent",
        }
    ).classes("w-full h-96")


# ---------------------------------------------------------------------------
# Feature: 5-tier radar chart (from DearPyGui's polar plot concept)
# ---------------------------------------------------------------------------


def render_radar_chart():
    """Render a 5-tier financial health radar chart.

    Concept from DearPyGui's polar/radar plot, implemented via ECharts.
    Shows liquidity, solvency, stability, profitability, growth as a
    radar/spider chart.
    """
    profile_path = Path("cache/company_profile.json")
    if not profile_path.exists():
        return

    try:
        profile = json.loads(profile_path.read_text())
        fh = profile.get("financial_health", {})
        tier_means = fh.get("tier_means", {})

        values = [
            tier_means.get("tier1", 50),
            tier_means.get("tier2", 50),
            tier_means.get("tier3", 50),
            tier_means.get("tier4", 50),
            tier_means.get("tier5", 50),
        ]
    except Exception:
        values = [50, 50, 50, 50, 50]

    ui.echart(
        {
            "radar": {
                "indicator": [
                    {"name": "Liquidity", "max": 100},
                    {"name": "Solvency", "max": 100},
                    {"name": "Stability", "max": 100},
                    {"name": "Profitability", "max": 100},
                    {"name": "Growth", "max": 100},
                ],
                "shape": "polygon",
                "splitArea": {"show": True, "areaStyle": {"opacity": 0.1}},
                "axisName": {"color": "#ccc"},
            },
            "series": [
                {
                    "type": "radar",
                    "data": [
                        {
                            "value": values,
                            "name": "Financial Health",
                            "areaStyle": {"opacity": 0.3},
                            "lineStyle": {"width": 2},
                        }
                    ],
                    "itemStyle": {"color": "#6c5ce7"},
                }
            ],
            "backgroundColor": "transparent",
        }
    ).classes("w-80 h-80")


# ---------------------------------------------------------------------------
# Feature: Status bar (from Textual's footer status concept)
# ---------------------------------------------------------------------------


def create_status_bar():
    """Bottom status bar showing system state at a glance.

    Ported from Textual's Footer widget concept -- always-visible
    status indicators at the bottom of the screen.
    """
    with (
        ui.footer().classes("bg-monokai-card text-gray-400 text-xs py-1 px-4"),
        ui.row().classes("w-full justify-between items-center"),
    ):
        with ui.row().classes("gap-4"):
            # Python version
            ui.label(f"Python {sys.version.split()[0]}")
            ui.separator().props("vertical")

            # Market status
            try:
                health_path = Path("cache/wrapper_health.json")
                if health_path.exists():
                    hdata = json.loads(health_path.read_text())
                    h = hdata.get("healthy", 0)
                    t = hdata.get("total_markets", 25)
                    ui.label(f"Markets: {h}/{t} OK").classes(
                        "text-green-400" if h == t else "text-yellow-400"
                    )
                else:
                    ui.label("Markets: unchecked").classes("text-gray-500")
            except Exception:
                ui.label("Markets: --")

            ui.separator().props("vertical")

            # LLM status
            keys = state.keys or load_env_keys()
            llm_count = sum(
                1
                for k in ["GEMINI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"]
                if keys.get(k)
            )
            ui.label(f"LLM: {llm_count} providers").classes(
                "text-green-400" if llm_count > 0 else "text-red-400"
            )

            ui.separator().props("vertical")

            # Live run indicator (telemetry only, no process handle)
            run_status = ui.label("Run: idle").classes("text-gray-500")

            def _refresh_run_status() -> None:
                current = rc.status(include_events=False)
                state_name = current.get("state", "idle")
                text, color = _STATUS_STYLES.get(state_name, _STATUS_STYLES["idle"])
                stage = current.get("stage") or ""
                if state_name == "idle":
                    run_status.set_text("Run: idle")
                else:
                    run_status.set_text(f"Run: {text.lower()}" + (f" {stage}" if stage else ""))
                run_status.classes(replace=f"text-xs {color}")

            _refresh_run_status()
            ui.timer(2.0, _refresh_run_status)

        with ui.row().classes("gap-4"):
            # Keyboard shortcuts hint (from Textual's key binding display)
            ui.label("Ctrl+N: New | Ctrl+H: Health | Ctrl+R: Report").classes("text-gray-600")


# ---------------------------------------------------------------------------
# Feature: Command palette (from Textual's Ctrl+P command palette)
# ---------------------------------------------------------------------------


def create_command_palette():
    """Quick command palette triggered by Ctrl+K.

    Ported from Textual's command palette concept -- type to search
    actions, markets, or companies without navigating menus.
    """
    dialog = ui.dialog()

    with (
        dialog,
        ui.card().classes("w-96 bg-monokai-surface"),
    ):
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("Command Palette").classes("text-sm text-gray-400")
            # The dialog is deliberately not `persistent`, but a visible
            # close button still matters: Escape is easy to miss.
            ui.button(icon="close", on_click=dialog.close).props("flat round dense")
        search_input = (
            ui.input(
                placeholder="Type a command... (market name, company, action)",
            )
            .classes("w-full")
            .props("autofocus outlined dense dark")
        )

        results_container = ui.column().classes("mt-2 max-h-64 overflow-auto")

        def on_search(e):
            results_container.clear()
            query = (e.value or "").lower().strip()
            if not query:
                return

            with results_container:
                # Search actions
                actions = [
                    ("New Analysis", "search", "analyze"),
                    ("View Report", "description", "report"),
                    ("Health Check", "monitor_heart", "health"),
                    ("Settings", "settings", "config"),
                    ("Clear Cache", "delete", "clear_cache"),
                ]
                for name, icon, _action in actions:
                    if query in name.lower():
                        with ui.row().classes(
                            "items-center gap-2 p-2 hover:bg-gray-700 cursor-pointer rounded"
                        ):
                            ui.icon(icon).classes("monokai-purple")
                            ui.label(name)

                # Search markets
                try:
                    from operator1.clients.pit_registry import MARKETS

                    for mid, minfo in MARKETS.items():
                        if query in minfo.country.lower() or query in mid.lower():
                            with ui.row().classes(
                                "items-center gap-2 p-2 hover:bg-gray-700 cursor-pointer rounded"
                            ):
                                ui.icon("flag").classes("text-green-400")
                                ui.label(f"{minfo.country} ({mid})")
                except Exception as exc:
                    logger.warning(
                        "%s step %r failed and was skipped: %s", __name__, "pit_registry", exc
                    )

        search_input.on("update:model-value", on_search)

    # Register Ctrl+K keyboard shortcut
    ui.keyboard(
        on_key=lambda e: (
            dialog.open() if e.key == "k" and e.action.keydown and e.modifiers.ctrl else None
        )
    )

    return dialog


# ---------------------------------------------------------------------------
# Feature: Notification toasts with auto-dismiss (from ttkbootstrap's Toasts)
# ---------------------------------------------------------------------------


# R138: these three call `_safe_notify`, not `ui.notify`. They had zero callers since they
# were added (03ed590) and were the ONLY ported dashboard feature never wired (the other
# five sections are: candlestick, radar, status bar, command palette, meter). Calling
# `ui.notify` directly from an async task raises RuntimeError on a closed page -- exactly
# the R137 defect -- so an unreferenced wrapper that does it is a trap: the next person who
# wires it into a background task reintroduces the bug. Routing through `_safe_notify`
# makes them safe to wire, and the R137 guard now also flags an async caller of an
# unguarded notify wrapper (it previously only matched the literal `notify` call).


def toast_success(msg: str):
    """Green success toast (from ttkbootstrap's Toast widget concept)."""
    _safe_notify(msg, type="positive", position="bottom-right", timeout=3000)


def toast_warning(msg: str):
    """Yellow warning toast."""
    _safe_notify(msg, type="warning", position="bottom-right", timeout=5000)


def toast_error(msg: str):
    """Red error toast that stays longer."""
    _safe_notify(msg, type="negative", position="bottom-right", timeout=8000)


# ---------------------------------------------------------------------------
# Feature: Meter/gauge widgets (from ttkbootstrap's Meter concept)
# Renders circular progress meters for key financial indicators
# ---------------------------------------------------------------------------


def render_meter(
    label: str, value: float, max_val: float = 100, color: str = "#42a5f5", suffix: str = ""
):
    """Circular meter gauge (concept from ttkbootstrap's Meter widget).

    Uses ECharts gauge series for a clean, modern circular indicator.
    """
    pct = min(value / max_val, 1.0) if max_val > 0 else 0

    # Color based on value
    if pct >= 0.7:
        color = "#00b894"  # Proton green
    elif pct >= 0.4:
        color = "#fdcb6e"  # Monokai amber
    else:
        color = "#e17055"  # Monokai coral

    ui.echart(
        {
            "series": [
                {
                    "type": "gauge",
                    "radius": "100%",
                    "startAngle": 200,
                    "endAngle": -20,
                    "min": 0,
                    "max": max_val,
                    "pointer": {"show": False},
                    "progress": {
                        "show": True,
                        "width": 12,
                        "roundCap": True,
                        "itemStyle": {"color": color},
                    },
                    "axisLine": {"lineStyle": {"width": 12, "color": [[1, "#333"]]}},
                    "axisTick": {"show": False},
                    "splitLine": {"show": False},
                    "axisLabel": {"show": False},
                    "title": {
                        "show": True,
                        "offsetCenter": [0, "70%"],
                        "fontSize": 12,
                        "color": "#aaa",
                    },
                    "detail": {
                        "fontSize": 24,
                        "offsetCenter": [0, "0%"],
                        "color": color,
                        "formatter": f"{{value}}{suffix}",
                    },
                    "data": [{"value": round(value, 1), "name": label}],
                }
            ],
            "backgroundColor": "transparent",
        }
    ).classes("w-40 h-40")


# ---------------------------------------------------------------------------
# App entry point (enhanced with features from all 4 platforms)
# ---------------------------------------------------------------------------


@ui.page("/")
def main_page():
    """Main entry point -- dashboard with a splash overlay."""
    # Build the real layout at page-build time.  NiceGUI 4 forbids top-level
    # layout elements (Header/Footer) inside another container, and building
    # the layout later from a timer would nest them under the splash column.
    create_main_layout()
    create_status_bar()
    create_command_palette()

    # The splash is an overlay, not a replacement page: the layout underneath
    # is already valid, and hiding the overlay cannot disturb the layout tree.
    splash = ui.column().classes("fixed inset-0 z-50 w-full")
    with splash:
        create_splash(lambda: splash.set_visibility(False))


def _inject_monokai_theme():
    """Inject Proton.me-inspired Monokai dark theme via CSS overrides.

    Color palette:
      - Background:     #1a1a2e (deep navy-purple)
      - Surface:        #16213e (dark slate)
      - Card:           #0f3460 (muted indigo)
      - Primary:        #6c5ce7 (Proton purple)
      - Secondary:      #a29bfe (light purple)
      - Success/Green:  #00b894 (Proton green)
      - Warning/Amber:  #fdcb6e (warm amber)
      - Error/Red:      #e17055 (soft coral)
      - Text primary:   #dfe6e9 (off-white)
      - Text secondary: #b2bec3 (muted gray)
      - Accent:         #e84393 (Monokai pink for highlights)
    """
    ui.add_head_html(
        """
    <style>
      /* Proton.me Monokai base */
      body, .q-page, .q-layout, .nicegui-content {
        background-color: #1a1a2e !important;
        color: #dfe6e9 !important;
      }
      .q-header {
        background-color: #0f3460 !important;
        border-bottom: 1px solid #6c5ce733 !important;
      }
      .q-footer {
        background-color: #0f3460 !important;
        border-top: 1px solid #6c5ce733 !important;
        color: #b2bec3 !important;
      }
      .q-drawer, .q-drawer__content {
        background-color: #16213e !important;
      }
      .q-card, .q-expansion-item, .q-table {
        background-color: #16213e !important;
        color: #dfe6e9 !important;
        border: 1px solid #6c5ce722 !important;
        border-radius: 8px !important;
      }
      .q-table__container {
        background-color: #16213e !important;
      }
      .q-table thead th {
        color: #a29bfe !important;
        border-bottom-color: #6c5ce744 !important;
      }
      .q-table tbody td {
        color: #dfe6e9 !important;
        border-bottom-color: #6c5ce722 !important;
      }
      .q-tab {
        color: #b2bec3 !important;
      }
      .q-tab--active {
        color: #6c5ce7 !important;
      }
      .q-tabs__content .q-tab__indicator {
        background-color: #6c5ce7 !important;
      }
      .q-tab-panel {
        background-color: #1a1a2e !important;
      }
      .q-btn {
        border-radius: 6px !important;
      }
      .q-separator {
        background-color: #6c5ce733 !important;
      }
      .q-badge {
        border-radius: 4px !important;
      }
      .q-linear-progress {
        border-radius: 4px !important;
      }
      .q-linear-progress__track {
        background-color: #16213e !important;
      }
      .q-input .q-field__control, .q-select .q-field__control {
        background-color: #16213e !important;
        color: #dfe6e9 !important;
        border: 1px solid #6c5ce744 !important;
        border-radius: 6px !important;
      }
      .q-input .q-field__label, .q-select .q-field__label {
        color: #b2bec3 !important;
      }
      .q-notification {
        background-color: #16213e !important;
        border: 1px solid #6c5ce744 !important;
        border-radius: 8px !important;
      }
      .q-toggle__inner--truthy .q-toggle__track {
        background-color: #6c5ce7 !important;
      }
      /* Scrollbar styling */
      ::-webkit-scrollbar {
        width: 8px;
        height: 8px;
      }
      ::-webkit-scrollbar-track {
        background: #1a1a2e;
      }
      ::-webkit-scrollbar-thumb {
        background: #6c5ce744;
        border-radius: 4px;
      }
      ::-webkit-scrollbar-thumb:hover {
        background: #6c5ce7;
      }
      /* ECharts transparent background */
      .nicegui-echart canvas {
        background: transparent !important;
      }
      /* Log area */
      .q-log {
        background-color: #0f3460 !important;
        color: #00b894 !important;
        font-family: 'JetBrains Mono', 'Fira Code', monospace !important;
        border: 1px solid #6c5ce733 !important;
        border-radius: 8px !important;
      }
      /* Custom accent classes */
      .monokai-purple { color: #6c5ce7 !important; }
      .monokai-green { color: #00b894 !important; }
      .monokai-pink { color: #e84393 !important; }
      .monokai-amber { color: #fdcb6e !important; }
      .monokai-coral { color: #e17055 !important; }
      .monokai-light { color: #dfe6e9 !important; }
      .monokai-muted { color: #b2bec3 !important; }
      .bg-monokai-surface { background-color: #16213e !important; }
      .bg-monokai-card { background-color: #0f3460 !important; }
      .bg-monokai-base { background-color: #1a1a2e !important; }
      .bg-monokai-purple { background-color: #6c5ce7 !important; }
    </style>
    """,
        shared=True,
    )


if __name__ == "__main__":
    _inject_monokai_theme()

    # Bind to loopback by default: this dashboard can start and stop the
    # pipeline, so exposing it on the LAN must be an explicit choice.
    host = os.environ.get("OP1_HOST", "127.0.0.1")
    port = int(os.environ.get("OP1_PORT", "8080"))

    # Record the dashboard pid next to the pipeline telemetry.  It is only
    # informational (the start script and systemd unit use it), never used
    # to decide whether a run is alive.  It is written from the startup hook,
    # not before ui.run: a failed bind must not leave a pid file pointing at
    # a process that never served anything.
    def _record_dashboard_pid() -> None:
        # Best-effort only: a read-only state dir must not block startup.
        with contextlib.suppress(OSError):
            (rc.telemetry.state_dir() / "dashboard.pid").write_text(
                str(os.getpid()), encoding="utf-8"
            )

    app.on_startup(_record_dashboard_pid)

    ui.run(
        title="Operator 1 -- Financial Analysis",
        dark=True,
        host=host,
        port=port,
        reload=False,
        show=False,  # Set to True for native window, False for server mode
    )
