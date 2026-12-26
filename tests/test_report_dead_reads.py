"""R192/R193 -- report sections read keys no producer ever wrote.

Three report reads were bound to names that nothing in the tree emits:

* ``_build_product_segments_section`` rendered ``HHI 0.000``, ``Lifecycle:
  Unknown`` and ``Pricing Power 0.000`` on every run because the segment
  analyzers return only ``segments``/``descriptions``/``n_segments``. The
  real HHI, growth runway, cannibalization rate and network-effect score are
  written to the cache by ``compute_product_metrics``.
* ``_build_recursive_predictions_section`` read ``n_days_predicted`` and
  ``confidence_decay``; ``RecursivePredictionResult.to_dict()`` emits
  ``total_steps`` and ``confidence_decay_rate``.
* ``_build_investment_thesis_scorecard`` read ``altman_z_score``,
  ``runway_months``, ``beneish_m_score`` from ``financial_health`` and
  ``accruals_signal``/``sue_score`` from ``current_state`` -- all real cache
  columns, none of them copied into the profile, so those tiers sat at their
  hardcoded neutral defaults.
"""

from __future__ import annotations

import pandas as pd

from operator1.report.profile_builder import (
    _build_current_state_section,
    _build_financial_health_section,
    product_segment_metrics,
)
from operator1.report.report_generator import (
    _build_investment_thesis_scorecard,
    _build_product_segments_section,
    _build_recursive_predictions_section,
)


def _cache(**cols: object) -> pd.DataFrame:
    idx = pd.bdate_range(start="2024-01-01", periods=3, name="date")
    data = {k: [v, v, v] for k, v in cols.items()}
    return pd.DataFrame(data, index=idx)


# ---------------------------------------------------------------------------
# the shared helper


def test_helper_returns_the_cache_backed_metrics():
    cache = _cache(
        segment_hhi=0.42,
        growth_runway_quarters=12.0,
        cannibalization_rate=0.15,
        network_effect_score=0.55,
    )
    assert product_segment_metrics(cache) == {
        "segment_hhi": 0.42,
        "growth_runway_quarters": 12.0,
        "cannibalization_rate": 0.15,
        "network_effect_score": 0.55,
    }


def test_helper_drops_unproduced_and_missing_columns():
    """Only columns that exist are returned -- no placeholders."""
    assert product_segment_metrics(_cache(close=100.0)) == {}
    assert product_segment_metrics(None) == {}


def test_helper_drops_nan_values():
    assert product_segment_metrics(_cache(segment_hhi=float("nan"))) == {}


# ---------------------------------------------------------------------------
# product segments section


def _segments_profile() -> dict[str, object]:
    return {
        "product_segments": {
            "available": True,
            "segments": {"iPhone": 0.7, "Mac": 0.3},
            "n_segments": 2,
            "dominant_segment": "iPhone",
            "dominant_segment_pct": 0.7,
            "segment_hhi": 0.58,
        }
    }


def test_segments_section_renders_the_real_hhi():
    out = _build_product_segments_section(_segments_profile())
    assert "HHI" in out
    assert "0.580" in out, out
    assert "0.000" not in out


def test_segments_section_omits_rows_that_have_no_producer():
    """No lifecycle or pricing-power row when the section carries neither."""
    out = _build_product_segments_section(_segments_profile())
    assert "Product Lifecycle" not in out
    assert "Pricing Power" not in out


def test_segments_section_still_renders_lifecycle_when_present():
    profile = _segments_profile()
    profile["product_segments"]["lifecycle_stage"] = "maturity"
    out = _build_product_segments_section(profile)
    assert "Product Lifecycle" in out
    assert "maturity".title() in out


def test_segments_section_renders_growth_runway():
    profile = _segments_profile()
    profile["product_segments"]["growth_runway_quarters"] = 12.0
    out = _build_product_segments_section(profile)
    assert "growth runway" in out.lower()
    assert "12" in out


# ---------------------------------------------------------------------------
# recursive predictions section


def _recursive_profile(rp: dict[str, object]) -> dict[str, object]:
    return {"extended_models": {"recursive_predictions": rp}}


def test_recursive_section_reads_total_steps():
    """to_dict() emits total_steps, not n_days_predicted."""
    out = _build_recursive_predictions_section(
        _recursive_profile({"available": True, "total_steps": 20, "method": "recursive_chaining"})
    )
    assert "Days predicted:** 20" in out, out


def test_recursive_section_renders_confidence_decay_rate():
    out = _build_recursive_predictions_section(
        _recursive_profile(
            {
                "available": True,
                "total_steps": 20,
                "confidence_decay_rate": 0.031,
            }
        )
    )
    assert "Confidence decay" in out
    assert "0.031" in out


def test_recursive_section_hides_decay_when_zero():
    out = _build_recursive_predictions_section(
        _recursive_profile({"available": True, "total_steps": 20, "confidence_decay_rate": 0.0})
    )
    assert "Confidence decay" not in out


# ---------------------------------------------------------------------------
# scorecard inputs now reach the profile


def test_scorecard_uses_the_altman_score_once_exposed():
    profile = {
        "financial_health": {"available": True, "altman_z_score": 3.5},
        "current_state": {"available": True},
        "product_catalysts": {"available": False},
        "unified_survival_system": {},
    }
    out = _build_investment_thesis_scorecard(profile)
    assert "| Balance Sheet | 85/100" in out, out


def test_scorecard_uses_accruals_and_sue_once_exposed():
    profile = {
        "financial_health": {
            "available": True,
            "beneish_m_score": -3.0,
            "altman_z_score": 3.5,
        },
        "current_state": {"available": True, "accruals_signal": 1.0, "sue_score": 2.0},
        "product_catalysts": {"available": False},
        "unified_survival_system": {},
    }
    out = _build_investment_thesis_scorecard(profile)
    assert "| Earnings Quality | 100/100" in out, out
    assert "| Inflection / Catalysts | 80/100" in out, out


def test_scorecard_neutral_defaults_without_the_cache_fields():
    """Negative control: the unexposed profile still renders the defaults."""
    profile = {
        "financial_health": {"available": True},
        "current_state": {"available": True},
        "product_catalysts": {"available": False},
        "unified_survival_system": {},
    }
    out = _build_investment_thesis_scorecard(profile)
    assert "| Balance Sheet | 50/100" in out, out
    assert "| Earnings Quality | 50/100" in out, out


def test_financial_health_section_exposes_altman_and_runway():
    cache = _cache(
        fh_altman_z_score=3.5,
        fh_altman_z_zone="safe",
        fh_beneish_m_score=-3.2,
        fh_runway_months=30.0,
    )
    section = _build_financial_health_section(cache, None)
    assert section["altman_z_score"] == 3.5
    assert section["altman_z_zone"] == "safe"
    assert section["beneish_m_score"] == -3.2
    assert section["runway_months"] == 30.0


def test_current_state_exposes_accruals_and_sue():
    section = _build_current_state_section(_cache(accruals_signal=0.5, sue_score=1.25))
    assert section["accruals_signal"] == 0.5
    assert section["sue_score"] == 1.25


def test_current_state_omits_absent_earnings_signals():
    section = _build_current_state_section(_cache(close=100.0))
    assert "accruals_signal" not in section
    assert "sue_score" not in section


def test_cache_to_scorecard_end_to_end():
    """The whole chain: cache columns reach the profile, and the scorecard
    reflects them instead of its neutral defaults."""
    cache = _cache(
        fh_altman_z_score=3.5,
        fh_altman_z_zone="safe",
        fh_beneish_m_score=-3.0,
        accruals_signal=1.0,
        sue_score=2.0,
    )
    profile = {
        "financial_health": _build_financial_health_section(cache, None),
        "current_state": _build_current_state_section(cache),
        "product_catalysts": {"available": False},
        "unified_survival_system": {},
    }
    out = _build_investment_thesis_scorecard(profile)
    assert "| Balance Sheet | 85/100" in out, out
    assert "| Earnings Quality | 100/100" in out, out
    assert "| Inflection / Catalysts | 80/100" in out, out


# ---------------------------------------------------------------------------
# R205 -- the HHI no-data sentinel must not be published


def test_no_segment_company_does_not_publish_the_hhi_sentinel():
    """`_compute_hhi({})` returns 1.0 ("assume concentrated"), so a company
    with zero product lines must not be labelled "Very High" concentration."""
    profile = {
        "product_segments": {
            "available": True,
            "n_segments": 0,
            "dominant_segment": "",
            "dominant_segment_pct": 0.0,
            "segment_hhi": 1.0,
        }
    }
    out = _build_product_segments_section(profile)
    assert "HHI" not in out, out
    assert "Very High" not in out, out


def test_real_segment_company_still_publishes_the_hhi():
    profile = {
        "product_segments": {
            "available": True,
            "n_segments": 2,
            "dominant_segment": "iPhone",
            "dominant_segment_pct": 0.7,
            "segment_hhi": 0.58,
        }
    }
    out = _build_product_segments_section(profile)
    assert "HHI" in out
    assert "0.580" in out


def test_single_segment_company_reports_full_concentration():
    """The sentinel case must not swallow a genuine 1.0 (one product line)."""
    profile = {
        "product_segments": {
            "available": True,
            "n_segments": 1,
            "dominant_segment": "OnlyProduct",
            "dominant_segment_pct": 1.0,
            "segment_hhi": 1.0,
        }
    }
    out = _build_product_segments_section(profile)
    assert "HHI" in out
    assert "Very High" in out
