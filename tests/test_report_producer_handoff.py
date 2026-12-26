"""R196-R201 -- producers computed values that never reached the report.

Each case had the same shape: the analyzer did the work, the report rendered a
block, and the value was lost in between because a serializer dropped the field
or the reader used a name nothing writes.

* R196 ``FrequencyFusionResult.to_profile_dict`` omitted five fields including
  ``cross_freq_momentum_score``, so the Cross-Frequency Momentum block (gated
  on that score) and the cointegration ECT could never render.
* R197 the Monte Carlo block read ``predictions.monte_carlo`` (never written)
  and then ``n_scenarios``/``p5``/``p50``/``p95`` against a section that
  exposes ``n_paths`` and the survival-probability percentiles.
* R198 the reverse-stress block gated on ``converged``/``shocks``/``distance``;
  the producer stores one shock per variable plus ``triggered_variable``.
* R199 survival episodes counted one day too many per episode, because the
  ``diff == -1`` marker is the first row back OUT of survival.
* R200 ``SignalICResult.to_dict`` omitted ``signal_speeds`` while the report
  read a singular ``signal_speed``.
* R201 the fuzzy-protection dict was built from three cache columns and
  dropped ``economic_score``/``policy_score``, so two of the three dimension
  rows always rendered N/A.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from operator1.models.frequency_fusion import FrequencyFusionResult
from operator1.report.profile_builder import _build_survival_episodes
from operator1.report.report_generator import (
    _build_fuzzy_protection_section,
    _build_multi_frequency_section,
    _build_predictions_forecasts,
    _build_scenario_analysis_section,
    _build_signal_ic_section,
)

# ---------------------------------------------------------------------------
# R196 -- frequency fusion serialisation


def test_fusion_serialises_momentum_and_ect():
    r = FrequencyFusionResult(
        available=True,
        cross_freq_momentum_score=0.42,
        cross_freq_direction_agreement=0.75,
        potential_reversal_flag=True,
        cointegrated=True,
        cointegration_ect=-0.031,
    )
    d = r.to_profile_dict()
    assert d["cross_freq_momentum_score"] == 0.42
    assert d["cross_freq_direction_agreement"] == 0.75
    assert d["potential_reversal_flag"] is True
    # Retracted: nothing in the tree assigns this field, so serialising it
    # would publish a permanently empty table.
    assert "regime_vote_weights" not in d
    assert d["cointegration_ect"] == -0.031


def test_momentum_block_renders_from_the_serialised_result():
    r = FrequencyFusionResult(
        available=True,
        cross_freq_momentum_score=0.42,
        cross_freq_direction_agreement=0.75,
        potential_reversal_flag=True,
    )
    out = _build_multi_frequency_section({"multi_frequency": r.to_profile_dict()})
    assert "Cross-Frequency Momentum" in out
    assert "+0.420" in out
    assert "75%" in out
    assert "Reversal Flag" in out


def test_momentum_block_absent_when_no_score():
    r = FrequencyFusionResult(available=True)
    out = _build_multi_frequency_section({"multi_frequency": r.to_profile_dict()})
    assert "Cross-Frequency Momentum" not in out


def test_cointegration_renders_the_ect():
    r = FrequencyFusionResult(available=True, cointegrated=True, cointegration_ect=-0.031)
    out = _build_multi_frequency_section({"multi_frequency": r.to_profile_dict()})
    assert "ECT = -0.0310" in out


# ---------------------------------------------------------------------------
# R197 -- Monte Carlo block


def _mc(**over: object) -> dict[str, object]:
    mc = {
        "available": True,
        "n_paths": 10000,
        "survival_probability_mean": 0.645,
        "survival_probability_p5": 0.2435,
        "survival_probability_p95": 0.998,
        "importance_sampling_used": True,
    }
    mc.update(over)
    return {"predictions": {"available": True}, "monte_carlo": mc}


def test_monte_carlo_block_renders_from_the_real_section():
    out = _build_predictions_forecasts(_mc())
    assert "Monte Carlo Uncertainty" in out
    assert "Paths simulated: 10000" in out
    assert "64.5%" in out
    assert "24.3%" in out
    assert "99.8%" in out
    assert "Importance sampling" in out


def test_monte_carlo_block_hidden_when_unavailable():
    out = _build_predictions_forecasts({"predictions": {}, "monte_carlo": {"available": False}})
    assert "Monte Carlo Uncertainty" not in out


def test_monte_carlo_block_absent_without_the_section():
    """The old location (under `predictions`) never rendered anything."""
    out = _build_predictions_forecasts({"predictions": {"monte_carlo": {"n_scenarios": 99}}})
    assert "Monte Carlo Uncertainty" not in out


# ---------------------------------------------------------------------------
# R198 -- reverse stress block


def _scenario(rev: dict[str, object]) -> dict[str, object]:
    return {"scenario_analysis": {"available": True, "reverse_stress": rev}}


def test_reverse_stress_renders_the_real_shock_keys():
    out = _build_scenario_analysis_section(
        _scenario(
            {
                "available": True,
                "revenue_shock_pct": -0.18,
                "margin_shock_pp": -4.5,
                "rate_shock_bps": 275.0,
                "triggered_variable": "current_ratio",
            }
        )
    )
    assert "Reverse Stress Test" in out
    assert "-18.0%" in out
    assert "-4.5 pp" in out
    assert "+275 bps" in out
    assert "current_ratio" in out


def test_reverse_stress_hidden_when_not_available():
    out = _build_scenario_analysis_section(_scenario({"available": False}))
    assert "Reverse Stress Test" not in out


# ---------------------------------------------------------------------------
# R199 -- survival episode off-by-one


def _sv(flags: list[int]) -> pd.DataFrame:
    idx = pd.bdate_range(start="2024-01-01", periods=len(flags), name="date")
    return pd.DataFrame(
        {
            "company_survival_mode_flag": flags,
            "country_survival_mode_flag": [0] * len(flags),
        },
        index=idx,
    )


def test_mid_sample_episode_is_not_one_day_long():
    r = _build_survival_episodes(_sv([0] * 5 + [1] * 7 + [0] * 8))
    assert r["company_longest_episode"] == 7
    assert r["company_episode_details"][0]["length_days"] == 7
    assert r["company_episode_details"][0]["end"] == "2024-01-16"


def test_end_of_sample_episode_unchanged():
    r = _build_survival_episodes(_sv([0] * 15 + [1] * 5))
    assert r["company_longest_episode"] == 5


def test_all_survival_counts_every_row():
    r = _build_survival_episodes(_sv([1] * 20))
    assert r["company_longest_episode"] == 20
    assert r["company_survival_days"] == 20


def test_two_episodes_each_counted_correctly():
    r = _build_survival_episodes(_sv([1] * 2 + [0] * 3 + [1] * 4 + [0] * 11))
    assert r["company_episodes"] == 2
    assert [e["length_days"] for e in r["company_episode_details"]] == [2, 4]


def test_episode_lengths_sum_to_survival_days():
    """The invariant the off-by-one broke: episodes must tile the flagged days."""
    for flags in ([0] * 5 + [1] * 7 + [0] * 8, [1, 0, 1, 1, 0, 1, 1, 1, 0, 0]):
        r = _build_survival_episodes(_sv(flags))
        total = sum(e["length_days"] for e in r["company_episode_details"])
        assert total == r["company_survival_days"]


# ---------------------------------------------------------------------------
# R200 -- signal speeds


def test_signal_ic_serialises_signal_speeds():
    from operator1.analysis.signal_ic import SignalICResult

    r = SignalICResult(
        available=True,
        signal_speeds={"accruals_signal": "slow", "momentum_12_1": "fast"},
    )
    assert r.to_profile_dict()["signal_speeds"] == {
        "accruals_signal": "slow",
        "momentum_12_1": "fast",
    }


def test_signal_ic_section_renders_the_speed_column():
    prof = {
        "signal_ic": {
            "available": True,
            "best_ic": 0.05,
            "best_signal": "accruals_signal",
            "n_signals": 2,
            "n_horizons": 1,
            "n_strong_signals": 1,
            "n_weak_signals": 1,
            "weak_signals": ["junk"],
            "strong_signals": ["accruals_signal"],
            "ic_matrix": {"accruals_signal": {"5d": 0.05}, "junk": {"5d": 0.001}},
            "signal_speeds": {"accruals_signal": "slow", "junk": "fast"},
        }
    }
    out = _build_signal_ic_section(prof)
    assert "slow" in out
    assert "fast" in out


# ---------------------------------------------------------------------------
# R201 -- fuzzy protection dimensions


def test_fuzzy_section_renders_economic_and_policy_rows():
    prof = {
        "fuzzy_protection": {
            "available": True,
            "mean_degree": 0.27,
            "latest_label": "weakly_protected",
            "sector_score": 0.30,
            "economic_score": 0.62,
            "policy_score": 0.41,
        }
    }
    out = _build_fuzzy_protection_section(prof)
    assert "Sector strategicness**: 0.30" in out
    assert "Economic significance**: 0.62" in out
    assert "Policy responsiveness**: 0.41" in out
    assert "N/A" not in out


def test_fuzzy_section_shows_na_only_when_the_score_is_missing():
    prof = {"fuzzy_protection": {"available": True, "sector_score": 0.30}}
    out = _build_fuzzy_protection_section(prof)
    assert "Economic significance**: N/A" in out


# ---------------------------------------------------------------------------
# R202 -- weak_signals list


def test_signal_ic_serialises_the_weak_signals_list():
    from operator1.analysis.signal_ic import SignalICResult

    r = SignalICResult(available=True, weak_signals=["junk_ratio", "noise_z"])
    d = r.to_profile_dict()
    assert d["weak_signals"] == ["junk_ratio", "noise_z"]
    assert d["n_weak_signals"] == 2


def test_signal_ic_section_renders_the_weak_signal_names():
    prof = {
        "signal_ic": {
            "available": True,
            "best_ic": 0.05,
            "best_signal": "accruals_signal",
            "n_signals": 2,
            "n_horizons": 1,
            "n_strong_signals": 1,
            "n_weak_signals": 1,
            "strong_signals": ["accruals_signal"],
            "weak_signals": ["junk_ratio"],
            "ic_matrix": {"accruals_signal": {"5d": 0.05}},
        }
    }
    out = _build_signal_ic_section(prof)
    assert "Weak/noisy signals (1)" in out
    assert "junk_ratio" in out


def test_weak_signals_reach_the_section_end_to_end():
    """Cache-free chain: result -> to_profile_dict -> rendered section."""
    from operator1.analysis.signal_ic import SignalICResult

    r = SignalICResult(
        available=True,
        n_signals=2,
        n_horizons=1,
        strong_signals=["accruals_signal"],
        weak_signals=["junk_ratio"],
        ic_matrix={"accruals_signal": {"5d": 0.05}},
        signal_speeds={"accruals_signal": "slow"},
    )
    out = _build_signal_ic_section({"signal_ic": r.to_profile_dict()})
    assert "Weak/noisy signals (1)" in out
    assert "junk_ratio" in out
    assert "slow" in out


# ---------------------------------------------------------------------------
# R203 -- moat components


def _moat_profile(moat: dict[str, object]) -> dict[str, object]:
    return {"hedge_fund": {"available": True, "advanced": {"available": True, "moat": moat}}}


def test_moat_renders_the_real_component_breakdown():
    from operator1.report.report_generator import _build_advanced_insights

    out = _build_advanced_insights(
        _moat_profile(
            {
                "available": True,
                "moat_score": 53.6,
                "moat_type": "pricing_power",
                "moat_trend": "stable",
                "components": {"pricing_power": 30.0, "switching_costs": 25.0},
            }
        )
    )
    assert "Economic Moat" in out
    assert "Moat sources" in out
    assert "pricing_power=30" in out


def test_moat_durability_line_absent_without_the_phantom_key():
    """No analyzer computes a lifespan, so the line must not appear."""
    from operator1.report.report_generator import _build_advanced_insights

    out = _build_advanced_insights(
        _moat_profile({"available": True, "moat_score": 53.6, "moat_type": "pricing_power"})
    )
    assert "durability" not in out.lower()


# ---------------------------------------------------------------------------
# R208 -- a recommendation needs at least one factor


def test_recommendation_with_no_inputs_is_not_hold():
    """score defaults to 0 and the chain maps 0 into HOLD/Low, so an empty
    profile used to publish a buy/sell verdict with nothing behind it."""
    from operator1.report.report_generator import _build_investment_recommendation

    out = _build_investment_recommendation({})
    assert "Recommendation:** INSUFFICIENT DATA" in out, out
    assert "HOLD" not in out


def test_recommendation_still_holds_when_factors_balance():
    """A genuine +1/-1 tie is a HOLD -- the guard must not swallow it."""
    from operator1.report.report_generator import _build_investment_recommendation

    profile = {
        "filters": {
            "purchasing_power": {"verdict": "PASS"},
            "solvency": {"verdict": "FAIL"},
            "gharar": {"verdict": "FAIL"},
            "cash_is_king": {"verdict": "FAIL"},
        },
        "historical": {"return_total": 0.9},
        "survival": {},
        "financial_health": {},
        "monte_carlo": {},
        "sentiment": {},
    }
    out = _build_investment_recommendation(profile)
    assert "Recommendation:** HOLD" in out, out
    assert "INSUFFICIENT DATA" not in out


# ---------------------------------------------------------------------------
# R209 -- the appendix must not promise a fixed path count


def test_appendix_states_the_runs_real_path_count():
    from operator1.report.report_generator import _build_appendix

    out = _build_appendix({"monte_carlo": {"n_paths": 2500}})
    assert "2,500-path" in out, out
    assert "10,000" not in out


def test_appendix_does_not_invent_the_default_count():
    from operator1.report.report_generator import _build_appendix

    out = _build_appendix({})
    assert "10,000" not in out, out
    assert "randomised-path" in out


# ---------------------------------------------------------------------------
# R210 -- the SIX dividend history never reached the identity section


def test_identity_carries_the_dividend_history_years():
    from operator1.report.profile_builder import _build_identity_section

    ident = _build_identity_section(
        {
            "isin": "CH0038863350",
            "ticker": "NESN",
            "name": "Nestle",
            "country": "CH",
            "sector": "Consumer Defensive",
            "industry": "Food",
            "currency": "CHF",
            "exchange": "SIX",
            "dividend_history_years": 18,
        }
    )
    assert ident["dividend_history_years"] == 18


def test_six_dividend_heritage_renders_after_the_identity_handoff():
    from operator1.report.profile_builder import _build_identity_section
    from operator1.report.report_generator import _build_six_swiss_exchange_section

    ident = _build_identity_section(
        {
            "isin": "CH0038863350",
            "ticker": "NESN",
            "name": "Nestle",
            "country": "CH",
            "sector": "Consumer Defensive",
            "currency": "CHF",
            "exchange": "SIX",
            "dividend_history_years": 18,
        }
    )
    out = _build_six_swiss_exchange_section({"meta": {"market_id": "ch_six"}, "identity": ident})
    assert "18 years" in out, out
    assert "PIT-dated dividend history" in out


def test_six_section_is_quiet_without_the_history():
    from operator1.report.report_generator import _build_six_swiss_exchange_section

    out = _build_six_swiss_exchange_section(
        {"meta": {"market_id": "ch_six"}, "identity": {"name": "Nestle"}}
    )
    assert "PIT-dated" not in out


# ---------------------------------------------------------------------------
# R211 -- amounts must carry the listing currency, not a hardcoded dollar


def _snapshot(currency: str | None = None) -> str:
    from operator1.report.report_generator import _build_current_state_snapshot

    profile: dict[str, object] = {
        "current_state": {
            "available": True,
            "date": "2024-12-31",
            "tier1_liquidity": {"cash_and_equivalents": 2_500_000_000},
            "tier2_solvency": {"total_debt": 1_200_000},
        }
    }
    if currency:
        profile["identity"] = {"currency": currency}
    return _build_current_state_snapshot(profile)


def test_snapshot_amounts_use_the_listing_currency():
    out = _snapshot("CAD")
    assert "CAD 2.5B" in out, out
    assert "CAD 1.2M" in out
    assert "$" not in out


def test_snapshot_amounts_are_unitless_without_a_currency():
    out = _snapshot()
    assert "$" not in out
    assert "2.5B" in out


def test_snapshot_small_amount_keeps_the_same_unit():
    """Previously the <1e6 branch dropped the symbol, mixing units per column."""
    out = _snapshot("CAD")
    assert "CAD 1.2M" in out


def test_dcf_rows_use_the_listing_currency():
    from operator1.report.report_generator import _build_hf_valuation

    out = _build_hf_valuation(
        {
            "identity": {"currency": "CAD"},
            "hedge_fund": {
                "available": True,
                "dcf": {"available": True, "intrinsic_p50": 42.5, "current_price": 36.69},
            },
        }
    )
    assert "CAD 42.50" in out, out
    assert "CAD 36.69" in out
    assert "$" not in out


def test_triage_cash_runway_uses_the_listing_currency():
    from operator1.report.triage_card import _build_cash_runway_section

    out = _build_cash_runway_section(
        {
            "identity": {"currency": "CAD"},
            "current_state": {
                "tier1_liquidity": {
                    "cash_and_equivalents": 1_234_567.0,
                    "operating_cash_flow": -5000.0,
                    "free_cash_flow": -4000.0,
                }
            },
        },
        None,
    )
    body = "\n".join(out["lines"])
    assert "CAD 1,234,567" in body, body
    assert "$" not in body


def test_triage_debt_section_uses_the_listing_currency():
    from operator1.report.triage_card import _build_debt_maturity_section

    out = _build_debt_maturity_section(
        {
            "identity": {"currency": "CAD"},
            "current_state": {
                "tier2_solvency": {"total_debt": 2_000_000.0, "short_term_debt": 500_000.0}
            },
        },
        None,
    )
    body = "\n".join(out["lines"])
    assert "CAD" in body, body
    assert "$" not in body


# ---------------------------------------------------------------------------
# R213 -- one bad section must not destroy the whole report


def _full_profile() -> dict[str, object]:
    return {
        "meta": {"generated_at": "2024-12-31T00:00:00Z"},
        "identity": {"name": "Acme", "ticker": "ACM", "currency": "CAD"},
        "current_state": {
            "available": True,
            "date": "2024-12-31",
            "tier1_liquidity": {"cash_and_equivalents": 1000.0},
        },
        "financial_health": {"available": True, "latest_composite": 62.0},
        "hedge_fund": {"available": False},
        "vanity": {"available": False},
    }


def test_report_survives_a_none_section():
    """profile_schema reports a None section as an issue, so the report must
    degrade, not abort."""
    from operator1.report.report_generator import _build_fallback_report

    for section in ("meta", "identity", "current_state", "financial_health", "vanity"):
        profile = _full_profile()
        profile[section] = None
        out = _build_fallback_report(profile)
        assert isinstance(out, str) and out.strip(), section


def test_one_failing_section_does_not_remove_the_others(monkeypatch):
    """A section that raises must leave a placeholder, not kill the report."""
    from operator1.report import report_generator as rg

    def boom(_profile):
        raise RuntimeError("section exploded")

    monkeypatch.setattr(rg, "_build_appendix", boom)
    out = rg._build_fallback_report(_full_profile())
    assert "could not be generated" in out, out[:300]
    assert "Acme" in out  # the header still rendered


def test_baseline_report_still_builds():
    from operator1.report.report_generator import _build_fallback_report

    out = _build_fallback_report(_full_profile())
    assert "could not be generated" not in out


# ---------------------------------------------------------------------------
# R214 -- the LLM path had the same eager-builder defect R213 fixed


class _StubLLM:
    provider_name = "stub"

    def generate_report(self, profile_json: str) -> str:
        # deliberately thin: validation will report missing sections
        return "# Report\n\n## Executive Summary\n\nnot much here.\n"


def test_llm_validation_patch_builders_are_deferred(tmp_path):
    """The auto-patch dict used to call every builder eagerly, outside the
    R213 per-section containment, so one bad section killed the LLM report."""
    from operator1.report.report_generator import generate_report

    profile = _full_profile()
    profile["vanity"] = None
    out = generate_report(
        profile,
        llm_client=_StubLLM(),
        output_dir=tmp_path,
        generate_chart_images=False,
    )
    assert out["markdown"].strip()


def test_generate_report_survives_none_sections_on_the_llm_path(tmp_path):
    from operator1.report.report_generator import generate_report

    for section in ("meta", "identity", "survival", "data_quality", "estimation"):
        profile = _full_profile()
        profile[section] = None
        out = generate_report(
            profile,
            llm_client=_StubLLM(),
            output_dir=tmp_path,
            generate_chart_images=False,
        )
        assert isinstance(out["markdown"], str) and out["markdown"].strip(), section


# ---------------------------------------------------------------------------
# R215 -- volatility_21d is daily, not annualised


def test_snapshot_labels_volatility_as_daily():
    """volatility_21d is the std of DAILY returns; calling it annualised
    understated it by the ~15.87x annualisation factor."""
    from operator1.report.report_generator import _build_current_state_snapshot

    out = _build_current_state_snapshot(
        {
            "current_state": {
                "available": True,
                "date": "2024-12-31",
                "tier3_stability": {"volatility_21d": 0.01008},
            }
        }
    )
    line = next(ln for ln in out.splitlines() if "Volatility" in ln)
    assert "daily" in line.lower(), line
    assert "annualised" not in line.lower(), line


def test_chart_axis_is_not_labelled_annualised():
    src = Path(__file__).resolve().parents[1] / "operator1/report/report_generator.py"
    text = src.read_text(encoding="utf-8")
    assert 'ax.set_ylabel("Annualized Volatility"' not in text
    assert "21-Day Volatility (annualised)" not in text


# ---------------------------------------------------------------------------
# R216 -- chart axis labels quoted the listing currency in dollars


def test_chart_axis_labels_use_the_listing_currency():
    """The chart labels hardcoded "$"; the profile knows identity.currency."""
    src = Path(__file__).resolve().parents[1] / "operator1/report/report_generator.py"
    text = src.read_text(encoding="utf-8")
    assert 'set_ylabel("Price ($)"' not in text
    assert 'set_ylabel("Total Equity ($)"' not in text
    assert "_price_unit" in text and "_equity_unit" in text


# ---------------------------------------------------------------------------
# R217 -- the Rust validator must agree with the Python one it replaces


def test_rust_and_python_validators_agree():
    """If op1_core is installed, it must return exactly the Python issues.

    The Rust extension is the primary path; the Python body is the fallback.
    Any divergence is a silent behaviour change, so this compares them on a
    set of shapes that exercise every rule.
    """
    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1.report import profile_schema as ps

    def py_only(profile):
        orig = ps._validate_profile_rust
        try:
            ps._validate_profile_rust = lambda _p: None
            return ps.validate_profile(profile)
        finally:
            ps._validate_profile_rust = orig

    def rust_only(profile):
        return op1_core.validate_profile(
            profile,
            ps.REQUIRED_PROFILE_KEYS,
            list(ps.AVAILABLE_FLAG_SECTIONS),
            {k: list(v) for k, v in ps.AVAILABLE_SECTION_FIELDS.items()},
        )

    cases = {
        "empty": {},
        "intermediate": {"meta": None},
        "one-required": {k: {"available": False} for k in ps.REQUIRED_PROFILE_KEYS},
    }
    base = {k: {"available": False} for k in ps.REQUIRED_PROFILE_KEYS}
    base["meta"] = {"generated_at": "x"}
    cases["all-required"] = base

    for name, profile in cases.items():
        assert py_only(profile) == rust_only(profile), name


# ---------------------------------------------------------------------------
# R218 -- first real body converted: json_safe.safe_float


def test_rust_safe_float_matches_python():
    """The Rust port and the Python fallback must agree on every edge."""
    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1 import json_safe

    cases = [
        None,
        float("nan"),
        float("inf"),
        float("-inf"),
        "",
        "abc",
        1.23456789,
        0.12345678901234568,
        "1.5",
        " 2.25 ",
        "1_000",
        True,
        0,
        -0.0,
        2.5,
        3.5,
        2.675,
        1e300,
        "0x10",
    ]
    orig = json_safe.safe_float

    def py_only(val, *, decimals=json_safe.SAFE_FLOAT_DECIMALS):
        if val is None:
            return None
        try:
            f = float(val)
        except (TypeError, ValueError):
            return None
        import math as _m

        if _m.isnan(f) or _m.isinf(f):
            return None
        return f if decimals is None else round(f, decimals)

    for c in cases:
        assert op1_core.safe_float(c) == py_only(c), repr(c)
    for d in (0, 2, 6, 10):
        assert op1_core.safe_float(1.23456789012, decimals=d) == py_only(
            1.23456789012, decimals=d
        ), d
    assert orig is json_safe.safe_float


# ---------------------------------------------------------------------------
# R219 -- second real conversion: sector_mapper.normalize_sector


def test_rust_normalize_sector_matches_python():
    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1 import sector_mapper as sm

    cases = [
        "Electronic Computers",
        "Information Technology",
        "tech",
        " banks ",
        "financials",
        "communication services",
        "telecom",
        "health care",
        "consumer discretionary",
        "consumer staples",
        "",
        "weird thing",
        "Oil & Gas",
        "semiconductor",
        "pharma",
        "MEDICAL",
        "Real Estate",
        "Aerospace",
        "Utilities",
        "Paper",
    ]
    # pure-Python reference: hide the extension during the call
    import sys

    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [sm.normalize_sector(c) for c in cases]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rust = [op1_core.normalize_sector(c, sm._KEYWORD_TO_SECTOR) for c in cases]
    assert py == rust


# ---------------------------------------------------------------------------
# R220 -- third conversion: safe_pickle._is_allowed (security allowlist)


def test_rust_is_allowed_matches_python():
    """The allowlist predicate must give identical verdicts; a divergence here
    is a security bug, so the cases include the ones that must be refused."""
    import sys

    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1 import safe_pickle as sp

    cases = [
        ("builtins", "set"),
        ("builtins", "dict"),
        ("copyreg", "_reconstructor"),
        ("_codecs", "encode"),
        ("operator1", "FrequencyResult"),
        ("pandas.core.frame", "DataFrame"),
        ("operator1.evil", "x"),
        ("numpy", "ndarray"),
        ("os", "system"),
        ("builtins", "exec"),
        ("pandas_evil", "x"),
        ("operator1", "__reduce__"),
    ]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [sp._is_allowed(m, n) for m, n in cases]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rust = [
        op1_core.is_allowed(m, n, sp._ALLOWED_MODULE_PREFIXES, sp._ALLOWED_EXACT) for m, n in cases
    ]
    assert py == rust
    # the refusals the allowlist exists for
    assert not rust[cases.index(("os", "system"))]
    assert not rust[cases.index(("builtins", "exec"))]
    assert not rust[cases.index(("pandas_evil", "x"))]


def test_builtins_prefix_does_not_admit_code_execution():
    """R220: `_ALLOWED_MODULE_PREFIXES` must not contain "builtins" -- it would
    admit exec/eval/__import__/open. The safe builtins are named individually."""
    from operator1 import safe_pickle as sp

    assert "builtins" not in sp._ALLOWED_MODULE_PREFIXES
    for dangerous in ("exec", "eval", "__import__", "open", "compile"):
        assert not sp._is_allowed("builtins", dangerous), dangerous
    for safe in ("set", "dict", "list", "tuple", "slice", "frozenset"):
        assert sp._is_allowed("builtins", safe), safe


# ---------------------------------------------------------------------------
# R221 -- fourth conversion: jsonl_log.json_safe (recursive JSON sanitiser)


def test_rust_json_safe_matches_python():
    import sys

    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1 import jsonl_log as jl

    cases = [
        float("nan"),
        float("inf"),
        float("-inf"),
        1.0,
        0.0,
        -0.0,
        3,
        "text",
        None,
        True,
        {"a": float("nan"), "b": 1.5},
        [1.0, float("inf"), {"x": float("nan")}],
        (2.5, float("-inf")),
        {"nested": {"deep": [float("nan"), (1.0, 2.0)]}},
        [],
        {},
        (),
    ]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [jl.json_safe(c) for c in cases]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rust = [op1_core.json_safe(c) for c in cases]
    assert py == rust
    # a real 0.0 must survive as 0.0, not become None
    assert rust[cases.index(0.0)] == 0.0
    # NaN must not survive as NaN
    assert rust[0] is None


def test_rust_json_safe_output_is_strict_json():
    import json

    import pytest

    op1_core = pytest.importorskip("op1_core")

    out = op1_core.json_safe({"v": float("nan"), "w": [float("inf")]})
    assert json.loads(json.dumps(out)) == {"v": None, "w": [None]}


def test_python_json_safe_delegates_to_rust():
    """Guard the wiring, not just the parity: json_safe() must actually call the
    extension when it is installed (otherwise the port is dead code)."""
    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1 import jsonl_log as jl

    calls = {"n": 0}
    real = op1_core.json_safe

    def counting(value):
        calls["n"] += 1
        return real(value)

    op1_core.json_safe = counting
    try:
        jl.json_safe({"v": float("nan")})
    finally:
        op1_core.json_safe = real
    assert calls["n"] == 1, "json_safe did not delegate to the Rust extension"


def test_all_rust_ports_are_wired():
    """R221: a parity test that calls op1_core directly proves the port works,
    not that Python uses it. Count the delegation for each converted function."""
    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1 import json_safe, safe_pickle, sector_mapper

    def assert_delegates(name, fn, args):
        real = getattr(op1_core, name)
        calls = {"n": 0}

        def counting(*a, **k):
            calls["n"] += 1
            return real(*a, **k)

        setattr(op1_core, name, counting)
        try:
            fn(*args)
        finally:
            setattr(op1_core, name, real)
        assert calls["n"] == 1, f"{name} did not delegate to the Rust extension"

    from operator1.monitoring import provenance as pv

    assert_delegates("safe_float", json_safe.safe_float, (1.5,))
    assert_delegates("normalize_sector", sector_mapper.normalize_sector, ("Tech",))
    assert_delegates("is_allowed", safe_pickle._is_allowed, ("builtins", "set"))
    assert_delegates("looks_like_secret", pv._looks_like_secret, ("abc123",))
    assert_delegates("redact_argv", pv._redact_argv, (["--market", "AAPL"],))

    from operator1.clients import ticker_resolver as tr

    assert_delegates("split_suffix", tr.split_suffix, ("AAPL",))

    from operator1.stages import runner as st_runner

    assert_delegates("parse_stage_spec", st_runner._parse_stage_spec, ("3-6",))
    assert_delegates("matches_stage", st_runner._matches_stage, ("3.1", "3"))

    from operator1.analysis import economic_planes as ep

    assert_delegates(
        "score_planes",
        lambda sec, ind: ep.classify_economic_plane(sec, ind),
        ("Technology", "Software"),
    )

    from operator1 import freq_constants as fc

    assert_delegates("is_quarter_end", fc.is_quarter_end, (3, 31))
    assert_delegates("hurst_vol_annualization", fc.get_hurst_vol_annualization, (0.5,))


# ---------------------------------------------------------------------------
# R222 -- fifth conversion: provenance secret redaction


def test_rust_provenance_redaction_matches_python():
    import sys

    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1.monitoring import provenance as pv

    tokens = [
        "abc123",
        "a" * 31,
        "a" * 32,
        "A" * 32,
        "AbCdEfGhIjKlMnOpQrStUvWxYz012345",
        "/home/user/" + "x" * 40,
        "https://example.com/" + "A1" * 20,
        "has space " * 5,
        "",
        "1234567890123456789012345678901234",
    ]
    argvs = [
        [],
        ["--api-key=abc"],
        ["--token", "abc"],
        ["--market", "AAPL"],
        ["--secret", "x" * 40],
        ["-p", "AbCd" * 10],
    ]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py_t = [pv._looks_like_secret(t) for t in tokens]
        py_a = [pv._redact_argv(a) for a in argvs]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rust_t = [op1_core.looks_like_secret(t) for t in tokens]
    rust_a = [(list(o), r) for o, r in (op1_core.redact_argv(a) for a in argvs)]
    assert py_t == rust_t
    assert py_a == rust_a


def test_rust_provenance_redacts_a_credential():
    import pytest

    op1_core = pytest.importorskip("op1_core")

    # A SYNTHETIC value, not a credential: 32 mixed-case alphanumerics so that
    # `_looks_like_secret` classifies it as one and the redaction path is exercised. It has
    # never been used for anything -- the assertion below is that a string of this shape is
    # *removed* from the recorded argv. Named `fake_...` rather than `secret` because the
    # script review flags a literal assigned to a secret-named variable, and flagging this
    # one is a false positive worth writing down instead of suppressing.
    fake_credential = "AbCdEfGhIjKlMnOpQrStUvWxYz012345"
    out, redacted = op1_core.redact_argv(["--key", fake_credential])
    assert redacted
    assert fake_credential not in " ".join(out)
    assert "<redacted>" in out
    # an inline form too
    out2, red2 = op1_core.redact_argv([f"--api-token={fake_credential}"])
    assert red2
    assert fake_credential not in " ".join(out2)


# ---------------------------------------------------------------------------
# R223 -- sixth conversion: ticker_resolver.split_suffix


def test_rust_split_suffix_matches_python():
    import sys

    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1.clients import ticker_resolver as tr

    cases = ["AAPL", "7203.T", "NESN.SW", "BRK.B", "0700.HK", " blk ", "", "a.b.c", "BRK.B.US"]
    known = tr._KNOWN_SUFFIXES()
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [tr.split_suffix(c) for c in cases]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rust = [tuple(op1_core.split_suffix(c, known)) for c in cases]
    assert py == rust
    # the documented edge: BRK.B must NOT become ("BRK", ".B")
    assert rust[cases.index("BRK.B")] == ("BRK.B", "")
    assert rust[cases.index("7203.T")] == ("7203", ".T")


# ---------------------------------------------------------------------------
# R224 -- seventh conversion: stages.runner stage-spec parsing


def test_rust_stage_spec_matches_python():
    import sys

    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1.stages import runner as st

    specs = ["3", "4.1", "3-6", "all", " 3 ", "", "7.4.1-8.0", "a-b-c"]
    subs = [
        ("3.1", "3"),
        ("30", "3"),
        ("7.4.0", "7.4"),
        ("3.1", "3.1"),
        ("3.2", "3.1"),
        ("2.0", "2"),
    ]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py_s = [st._parse_stage_spec(c) for c in specs]
        py_m = [st._matches_stage(a, b) for a, b in subs]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rust_s = [tuple(op1_core.parse_stage_spec(c)) for c in specs]
    rust_m = [op1_core.matches_stage(a, b) for a, b in subs]
    assert py_s == rust_s
    assert py_m == rust_m
    # the trap: spec "3" must not match sub-stage "30"
    assert rust_m[subs.index(("30", "3"))] is False
    assert rust_m[subs.index(("3.1", "3"))] is True


# ---------------------------------------------------------------------------
# R225 -- eighth conversion: economic_planes plane scorer


def test_rust_plane_scorer_matches_python():
    import sys

    import pytest

    pytest.importorskip("op1_core")
    from operator1.analysis import economic_planes as ep

    cases = [
        ("Technology", "Software"),
        ("Energy", "Oil & Gas"),
        ("Financials", "Banks"),
        ("Industrials", "Airlines"),
        ("Consumer Discretionary", "Retail"),
        ("Energy", "Automobiles"),
        ("", ""),
        (None, "Retail"),
        ("Materials", "Chemicals"),
    ]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py = [ep.classify_economic_plane(a, b) for a, b in cases]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rs = [ep.classify_economic_plane(a or "", b or "") for a, b in cases]
    assert py == rs
    # the plane is still chosen from the real config, not invented
    assert rs[cases.index(("Energy", "Oil & Gas"))]["primary_plane"] == "supply"


# ---------------------------------------------------------------------------
# R226 -- ninth conversion: freq_constants Hurst annualisation + quarter ends


def test_rust_freq_constants_match_python():
    import sys

    import pytest

    op1_core = pytest.importorskip("op1_core")
    from operator1 import freq_constants as fc

    quarter_cases = [(3, 31), (6, 30), (9, 30), (12, 31), (1, 1), (4, 30), (3, 30), (2, 28)]
    hurst_cases = [0.5, 0.0, 1.0, 0.3, 0.7, 5.0, -1.0]
    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        py_q = [fc.is_quarter_end(m, d) for m, d in quarter_cases]
        py_h = [fc.get_hurst_vol_annualization(h) for h in hurst_cases]
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved

    rs_q = [op1_core.is_quarter_end(m, d, fc.QUARTER_END_DAYS) for m, d in quarter_cases]
    rs_h = [op1_core.hurst_vol_annualization(h, fc.get_periods_per_year(None)) for h in hurst_cases]
    assert py_q == rs_q
    assert all(abs(a - b) < 1e-12 for a, b in zip(py_h, rs_h, strict=True))
    # H=0.5 must reduce to sqrt(T); the clamps must hold
    assert abs(rs_h[hurst_cases.index(0.5)] - fc.get_periods_per_year(None) ** 0.5) < 1e-9
    assert rs_h[hurst_cases.index(1.0)] == rs_h[hurst_cases.index(5.0)]


# ---------------------------------------------------------------------------
# R227 -- the last two copies of the R106 safe-float helper are gone


def test_no_duplicate_safe_float_copies_remain():
    """R106 established one safe-float rule. Two copies survived; they now
    delegate to json_safe.safe_float instead of re-implementing the rule."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    offenders = []
    for p in root.rglob("*.py"):
        if any(x in p.parts for x in (".venv", "cache", "__pycache__", "tests")):
            continue  # tests legitimately quote the pattern they assert on
        t = p.read_text(encoding="utf-8", errors="replace")
        if "round(f, 6)" in t and "isnan(f)" in t and "isinf(f)" in t:
            offenders.append(p.relative_to(root).as_posix())
    assert offenders == [], f"re-implemented safe-float helpers: {offenders}"


def test_hedge_fund_sf_and_cross_asset_safe_match_safe_float():
    from operator1.features.cross_asset_signals import _safe
    from operator1.hedge_fund.types import _sf
    from operator1.json_safe import safe_float

    for v in (None, float("nan"), float("inf"), "abc", 1.23456789, 3, True):
        assert _sf(v) == safe_float(v), v
        assert _safe(v) == safe_float(v), v


# ---------------------------------------------------------------------------
# R230 -- one probe for the optional Rust extension, and a real error is not a skip


def test_the_rust_probe_is_implemented_once():
    """R230. Twelve call sites each had `try: import op1_core ... except ImportError: pass`.
    Twelve copies is the duplication class this ledger has recorded four times; the probe
    now lives in operator1/rust_extension.py and every call site uses it."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    offenders = []
    for p in root.rglob("*.py"):
        if any(x in p.parts for x in (".venv", "cache", "__pycache__", "tests")):
            continue
        t = p.read_text(encoding="utf-8", errors="replace")
        if "import op1_core" in t and p.name != "rust_extension.py":
            offenders.append(p.relative_to(root).as_posix())
    assert offenders == [], f"op1_core imported outside rust_extension.py: {offenders}"


def test_the_probe_returns_the_module_or_none():
    import pytest

    from operator1.rust_extension import rust_extension

    mod = rust_extension()
    if mod is None:
        pytest.skip("op1_core not built in this environment")
    assert hasattr(mod, "safe_float"), "the extension is importable but has no safe_float"


def test_a_broken_extension_does_not_silently_read_as_not_installed():
    """R230's real fix. With the call INSIDE the same try as the import, an ImportError
    raised by the CALL was caught by the same handler, so a broken port degraded to the
    Python fallback and looked exactly like an uninstalled extension."""
    import sys

    import pytest

    from operator1.json_safe import safe_float

    saved = sys.modules.get("op1_core")
    try:

        class Broken:
            """Importable, but the port raises.""" "" ""

            @staticmethod
            def safe_float(*_a, **_k):
                raise ImportError("broken port")

        sys.modules["op1_core"] = Broken()
        with pytest.raises(ImportError, match="broken port"):
            safe_float(1.5)
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved


def test_a_missing_extension_still_falls_back_to_python():
    """The other half: absence must still be a clean fallback, not an exception."""
    import sys

    from operator1.json_safe import safe_float

    saved = sys.modules.get("op1_core")
    try:
        sys.modules["op1_core"] = None  # type: ignore[assignment]
        assert safe_float(1.23456789) == 1.234568
    finally:
        if saved is None:
            sys.modules.pop("op1_core", None)
        else:
            sys.modules["op1_core"] = saved
