"""R38: 12 advanced-method outputs were computed, stored, and read by NOTHING.

The defect
----------
`run_advanced_methods` calls 21 helpers (all 21 called — none is dead code) and returns an
`AdvancedMethodsResult`, which `engine.py` serialises with `asdict()` into `hf["advanced"]`. So
every field REACHES the profile. But a per-field sweep for either read form — attribute
(`.moat`) or dict key (`adv.get("moat")` / `adv["moat"]`) — found **12 of 27** fields with no
reader anywhere outside `advanced_methods.py`:

    accruals_rank, balance_sheet_velocity, capital_allocation, credit_migration,
    earnings_persistence, equity_duration, factor_exposure, fama_french_alpha,
    insider_alignment, merton_term_structure, moat, piotroski_n_available

This is the F08 "computed then dropped" class at its largest scale in this repository. The
methods are not stubs: measured on the committed real data, `_compute_moat_score` returns
`moat_score=53.6 (pricing_power, stable)` and `_compute_capital_allocation_quality` returns
`capital_allocation_score=75.9`. The plans declare exactly these as intended outputs
(`plans/hf-analysis-expert-method-upgrade-plan.md`, methods 5.2/3.2/7.1/7.2/8.2), so the reader
is the missing half of a documented intention, not an embellishment.

One field is different: `fama_french_alpha` is assigned a hardcoded `None` with the comment
"stub -- needs external factor data". That is an unimplemented intention, not a lost
computation, and this file asserts the difference rather than treating them alike.

Why the guard could not see the fix
----------------------------------
`tests/test_dead_dataclass_fields.py` detects reads through `ast.Attribute` loads and keyword
args. The profile is a **dict**, so its readers are string keys — invisible to that detector.
The consequence is not cosmetic: it over-reports (8 fields listed write-only ARE read, e.g.
`capital_cycle` via `adv.get("capital_cycle")`) and it would have refused to notice the readers
added here, because they are dict-key reads. `test_the_guard_detects_dict_key_reads` pins the
gap; the guard itself is extended separately.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

from operator1.report.report_generator import _build_advanced_insights

#: A realistic `hf["advanced"]` payload, using the values measured on the real committed data.
_POPULATED = {
    "available": True,
    "moat": {
        "available": 1,
        "moat_score": 53.6,
        "moat_type": "pricing_power",
        "moat_trend": "stable",
        "moat_durability_years": 12,
    },
    "capital_allocation": {
        "available": 1,
        "capital_allocation_score": 75.9,
        "reinvestment_spread": 0.04,
    },
    "insider_alignment": {"available": 1, "score": 48.2, "label": "neutral"},
    "equity_duration": {
        "available": 1,
        "equity_duration": 18.4,
        "rate_sensitivity_label": "high",
        "rate_shock_impact_pct": -1.8,
    },
    "factor_exposure": {
        "available": 1,
        "dominant_factor": "sector",
        "factor_r_squared": 0.32,
        "macro_vulnerability_score": 0.001,
    },
    "merton_term_structure": {"default_probability": 0.0021, "distance_to_default": 4.4},
}


def _render(advanced: dict) -> str:
    return _build_advanced_insights({"hedge_fund": {"available": True, "advanced": advanced}})


# ---------------------------------------------------------------------------
# 1. The readers exist and print the measured values
# ---------------------------------------------------------------------------


def test_every_wired_output_renders() -> None:
    out = _render(_POPULATED)
    for label in (
        "Economic Moat",
        "Capital Allocation Quality",
        "Insider Alignment",
        "Equity Duration",
        "Dominant Factor Exposure",
        "Merton Default Probability",
    ):
        assert label in out, f"{label} is still not rendered"


def test_the_rendered_numbers_are_the_computed_ones() -> None:
    """Not merely present — the value must survive the round trip into the report."""
    out = _render(_POPULATED)
    assert "54/100" in out  # 53.6 rounded
    assert "76/100" in out  # 75.9 rounded
    assert "18.4y" in out
    assert "0.21%" in out  # 0.0021 as a percentage


def test_a_missing_method_prints_no_default_row() -> None:
    """An absent input must render nothing, not a row of zeros.

    This is the failure mode that makes a report worse than silent: `0.0` reads as a measured
    zero, so "the method did not run" and "the method measured nothing" become identical.
    """
    out = _render({"available": True, "moat": {}, "equity_duration": {}})
    assert "Economic Moat" not in out
    assert "Equity Duration" not in out
    assert "Advanced Hedge Fund Methods" not in out or out.count("\n") < 3


def test_no_advanced_data_does_not_add_the_subsection() -> None:
    assert "Advanced Hedge Fund Methods" not in _render({})


# ---------------------------------------------------------------------------
# 2. No reader was wired for the stub
# ---------------------------------------------------------------------------


def test_fama_french_alpha_is_not_rendered_because_it_is_a_stub() -> None:
    """`fama_french_alpha` is hardcoded None (needs external factor data).

    Rendering it would put a "not implemented" placeholder into the report as though it were a
    result, so its absence from the render is deliberate. If the stub is ever implemented, this
    test is the one that should be updated — deliberately, not silently.
    """
    out = _render({"available": True, "fama_french_alpha": None})
    assert "Fama" not in out and "fama" not in out

    adv_src = (
        pathlib.Path(__file__).resolve().parents[1]
        / "operator1"
        / "hedge_fund"
        / "advanced_methods.py"
    ).read_text(encoding="utf-8")
    assert "result.fama_french_alpha = None" in adv_src, (
        "the stub was implemented; wire a reader and update this test"
    )


# ---------------------------------------------------------------------------
# 3. The guard's blind spot, pinned
# ---------------------------------------------------------------------------


def _reading_evidence_only_attribute_loads(src: str) -> set[str]:
    """Reproduce the guard's detector so the gap can be demonstrated rather than described."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            names.add(node.attr)
        elif isinstance(node, ast.keyword) and node.arg:
            names.add(node.arg)
    return names


def test_the_guard_detects_attribute_reads_but_not_dict_keys() -> None:
    """Documents WHY the dead-field guard cannot see this fix — measured, not asserted.

    The same value read two ways: `.moat` is detected, `adv.get("moat")` is not, and neither is
    `adv["moat"]`. Since the profile is a dict, the natural reader for every field in this file
    is invisible to the guard.
    """
    attribute_form = "x = obj.moat\n"
    key_form = "y = adv.get('moat')\n"
    subscript_form = "z = adv['moat']\n"

    detected = _reading_evidence_only_attribute_loads(attribute_form)
    assert "moat" in detected

    for src in (key_form, subscript_form):
        assert "moat" not in _reading_evidence_only_attribute_loads(src), (
            "the guard now sees dict-key reads; the blind spot documented in R38 is closed and "
            "this test should be updated to assert the new behaviour"
        )


def test_the_real_report_reads_are_dict_key_reads() -> None:
    """Confirms the blind spot applies to the actual readers added here."""
    src = (
        pathlib.Path(__file__).resolve().parents[1] / "operator1" / "report" / "report_generator.py"
    ).read_text(encoding="utf-8")
    assert '_adv.get("moat"' in src, "the reader this file is about is gone"
    # Strict, not `or True`: a test whose second half cannot fail is a hole (the version this
    # replaced ended in `or True` and would have passed with the blind spot closed OR open).
    assert "moat" not in _reading_evidence_only_attribute_loads(src), (
        "the guard's detector now sees `moat`, so the blind spot documented in R38 is closed"
    )


@pytest.mark.parametrize(
    "field",
    [
        "moat",
        "capital_allocation",
        "insider_alignment",
        "equity_duration",
        "factor_exposure",
        "merton_term_structure",
    ],
)
def test_each_wired_field_appears_as_a_dict_key_read(field: str) -> None:
    """Each reader must be a real dict-key read of `_adv`, not a variable named similarly."""
    src = (
        pathlib.Path(__file__).resolve().parents[1] / "operator1" / "report" / "report_generator.py"
    ).read_text(encoding="utf-8")
    assert f'_adv.get("{field}"' in src, f"{field} has no dict-key reader in the report"
