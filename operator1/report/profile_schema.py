"""Profile schema validation for Operator 1.

Defines the expected structure of the company profile dict that flows
between the profile builder (G1) and the report generator (H1).

Adding a new section to the pipeline requires:
1. Adding it to REQUIRED_PROFILE_KEYS here
2. Building it in profile_builder.py
3. Consuming it in report_generator.py

The validate() function catches mismatches at runtime rather than
letting them surface as silent "No data available" sections in the report.
"""

from __future__ import annotations

import logging
from typing import Any

from operator1.rust_extension import rust_extension

logger = logging.getLogger(__name__)

# Every profile dict must contain these top-level keys.
# Each key maps to the module that produces it.
REQUIRED_PROFILE_KEYS: dict[str, str] = {
    "meta": "profile_builder (always present)",
    "identity": "_build_identity_section()",
    "current_state": "_build_current_state_section()",
    "historical": "_build_historical_section()",
    "survival": "_build_survival_section()",
    "survival_episodes": "_build_survival_episodes()",
    "vanity": "_build_vanity_section()",
    "linked_entities": "_build_linked_section()",
    "regimes": "_build_regime_section()",
    "predictions": "_build_predictions_section()",
    "monte_carlo": "_build_monte_carlo_section()",
    "model_metrics": "_build_model_metrics_section()",
    "filters": "_build_ethical_filters_section()",
    "graph_risk": "graph_risk_result or {available: False}",
    "game_theory": "game_theory_result or {available: False}",
    "fuzzy_protection": "fuzzy_protection_result or {available: False}",
    "pid_controller": "pid_summary or {available: False}",
    "financial_health": "_build_financial_health_section()",
    "sentiment": "_build_sentiment_section()",
    "peer_ranking": "_build_peer_ranking_section()",
    "macro_quadrant": "_build_macro_quadrant_section()",
    "conflict_risk": "_build_conflict_risk_profile_section()",
    "data_quality": "_build_data_quality_section()",
    "estimation": "_build_estimation_section()",
    "failed_modules": "_build_failed_modules_section()",
}

# Optional keys that may be present but are not required.
OPTIONAL_PROFILE_KEYS: set[str] = {
    "extended_models",
    "ohlc_predictions",
    "filing_calendar",
    "economic_plane",
    "linked_conflict",
    "conformal_intervals",
    "shap_explanations",
    "historical_analogs",
    "patterns",
    "cycle_decomposition",
    "institutional_holders",
    "institutional_ownership_analysis",
    "unified_survival_system",
    "scenario_analysis",
    "corporate_structure",
    "market_buying_power",
    "product_catalysts",
    "macro_indicators",
    "synergies_applied",
    "enriched_survival_timeline",
    "predicted_regime_shifts",
    "model_diagnostics",
    "supply_chain_stress",
    "multi_frequency",
    "signal_ic",
    "prediction_log",
    "position_signal",
    "hedge_fund",
    # R192: registered late. `product_segments` is injected by main.py and
    # backtest_runner.py, defaulted by profile_builder's _DEFAULT_SECTIONS, and
    # consumed by the report, but it was absent from this list while every
    # sibling section was present.
    "product_segments",
}


# Section -> the sub-keys the report renders from it, checked only when the
# section reports `available: True` (an unavailable section is a legitimate
# stub, so it carries no contract).
#
# R192-R203 were one class of defect: the report read a sub-key the producer
# never wrote, so a block rendered a placeholder, a blank column, or nothing at
# all, with no warning. Declaring the contract here turns that silent failure
# into a logged issue the moment a producer stops emitting a field the report
# depends on -- the section-level idea of the registry above, applied one level
# down.
#
# A key that legitimately varies by run (e.g. `cross_freq_momentum_score` is 0
# when no frequency has a direction) does not belong here: this is a contract,
# not a snapshot of one profile.
AVAILABLE_SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    # R192/R197/R200/R202
    "product_segments": ("n_segments",),
    "monte_carlo": ("n_paths", "survival_probability_mean"),
    "signal_ic": ("ic_matrix", "signal_speeds"),
    # R194/R201
    "financial_health": ("latest_composite",),
    "fuzzy_protection": ("mean_degree",),
    # R196
    "multi_frequency": ("n_frequencies_used",),
}

# Sections that must carry an `available` flag when they are present as a dict.
AVAILABLE_FLAG_SECTIONS: tuple[str, ...] = (
    "graph_risk",
    "game_theory",
    "fuzzy_protection",
    "pid_controller",
    "conflict_risk",
    "predicted_regime_shifts",
    "model_diagnostics",
    "supply_chain_stress",
)


def _validate_profile_rust(profile: dict[str, Any]) -> list[str] | None:
    """Run the Rust-backed checker when the extension is installed.

    Returns None when the extension is unavailable so the caller falls back to
    the pure-Python implementation; the two are kept in step by the tests.
    """
    _rust = rust_extension()
    if _rust is None:
        return None
    try:
        return _rust.validate_profile(
            profile,
            REQUIRED_PROFILE_KEYS,
            list(AVAILABLE_FLAG_SECTIONS),
            {k: list(v) for k, v in AVAILABLE_SECTION_FIELDS.items()},
        )
    except Exception:  # a bad FFI edge must not break validation
        return None


def validate_profile(profile: dict[str, Any]) -> list[str]:
    """Validate that a profile dict contains all required keys.

    Parameters
    ----------
    profile:
        Company profile dict from ``build_company_profile()``.

    Returns
    -------
    List of issue strings. Empty list means the profile is valid.
    """
    _rust_issues = _validate_profile_rust(profile)
    if _rust_issues is not None:
        if _rust_issues:
            logger.warning(
                "Profile validation found %d issues:\n  %s",
                len(_rust_issues),
                "\n  ".join(_rust_issues),
            )
        else:
            logger.debug("Profile validation passed (%d keys present).", len(profile))
        return _rust_issues

    issues: list[str] = []

    for key, producer in REQUIRED_PROFILE_KEYS.items():
        if key not in profile:
            issues.append(f"Missing required key '{key}' (produced by: {producer})")
        elif profile[key] is None:
            issues.append(f"Key '{key}' is None (produced by: {producer})")

    # Check that available sections have the 'available' flag
    for key in AVAILABLE_FLAG_SECTIONS:
        section = profile.get(key, {})
        if isinstance(section, dict) and "available" not in section:
            issues.append(
                f"Section '{key}' is missing 'available' flag "
                f"(should be True/False for optional sections)"
            )

    # Contract level: an available section must carry the sub-keys the report
    # renders from it (R192-R203 were all silent misses of this kind).
    for key, required_fields in AVAILABLE_SECTION_FIELDS.items():
        section = profile.get(key)
        if not isinstance(section, dict) or not section.get("available"):
            continue
        missing = [f for f in required_fields if f not in section]
        if missing:
            issues.append(
                f"Section '{key}' reports available but is missing "
                f"{', '.join(repr(m) for m in missing)} that the report renders"
            )

    if issues:
        logger.warning(
            "Profile validation found %d issues:\n  %s",
            len(issues),
            "\n  ".join(issues),
        )
    else:
        logger.debug("Profile validation passed (%d keys present).", len(profile))

    return issues


def validate_profile_strict(profile: dict[str, Any]) -> None:
    """Validate profile and raise ValueError if invalid.

    Use this in test assertions.
    """
    issues = validate_profile(profile)
    if issues:
        raise ValueError(
            f"Profile validation failed with {len(issues)} issues:\n"
            + "\n".join(f"  - {i}" for i in issues)
        )
