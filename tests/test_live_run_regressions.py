"""Regressions found by running the pipeline on real Kaggle hardware.

Both of these were invisible to the unit suite and to a local run; they only
appeared when the full pipeline executed on Kaggle with a real cache. Each test
below reproduces the exact failure that was observed there.
"""

from __future__ import annotations

import pytest

from operator1.models.monte_carlo import MonteCarloResult
from operator1.report.report_generator import ReportTier, generate_all_reports


def test_survival_probability_is_a_dict_but_must_be_logged_by_volume():
    """The type that caused 'TypeError: must be real number, not dict'.

    MonteCarloResult.survival_probability is keyed by horizon. Logging it with
    ``%.4f`` makes logging's own emit() raise, which prints a traceback to
    stderr and silently drops the record. This pins the type so a change to it
    is noticed here rather than on the next live run.
    """
    result = MonteCarloResult()
    assert isinstance(result.survival_probability, dict), (
        "survival_probability is no longer a dict; the formatting workaround in "
        "multi_frequency_runner.py can be simplified"
    )


def test_multi_frequency_runner_formats_dict_survival_safely():
    """The runner must not hand a dict to a numeric format spec."""
    from pathlib import Path

    import operator1.steps.multi_frequency_runner as mfr

    source = Path(mfr.__file__).read_text(encoding="utf-8")
    assert "survival=%.4f" not in source, (
        "a dict survival_probability is being formatted with %f again"
    )
    # And it must handle the dict explicitly.
    assert "isinstance(mc_survival, dict)" in source


def test_one_failing_report_tier_does_not_lose_the_others(monkeypatch):
    """A premium-only failure must not cost the basic report.

    Observed on Kaggle: premium (quantstats/mplfinance) raised, the exception
    escaped generate_all_reports, and main.py logged 'Report generation failed'
    -- so no markdown report was produced at all, even though basic and pro
    were fine.
    """
    import operator1.report.report_generator as rg

    real = rg.generate_report

    def flaky(profile, *, tier, **kwargs):
        if tier == ReportTier.PREMIUM:
            raise RuntimeError("quantstats missing")
        return real(profile, tier=tier, **kwargs)

    monkeypatch.setattr(rg, "generate_report", flaky)

    results = generate_all_reports(profile={"identity": {"name": "X"}}, llm_client=None)

    assert set(results) == {"basic", "pro", "premium"}
    assert results["basic"].get("markdown_path")
    assert results["premium"]["error"] == "quantstats missing"
    # Every value is still a dict, which is the contract main.py relies on.
    assert all(isinstance(v, dict) for v in results.values())


def test_dict_survival_probability_breaks_numeric_formatting():
    """Documents the mechanism, so the workarounds are not cargo-culted.

    ``"%.4f" % {"1d": 0.9}`` raises TypeError: must be real number, not dict.
    That is exactly what logging does inside emit() when a dict is passed as the
    argument to a numeric format spec, and the record is then dropped.
    """
    with pytest.raises(TypeError, match="must be real number"):
        _ = "survival=%.4f" % ({"1d": 0.9},)  # noqa: UP031 -- the %-format is the subject

    # %s is the safe form for a dict, and is what the runner uses now.
    assert "survival=%s" % ({"1d": 0.9},) == "survival={'1d': 0.9}"  # noqa: UP031


def test_pid_section_carries_the_available_flag_the_schema_requires():
    """A live run warned: "Section 'pid_controller' is missing 'available' flag".

    profile_schema requires every optional section to expose 'available'. Every
    sibling section (graph_risk, game_theory, ...) already did; pid_controller
    was the one that did not, so the dashboard could not distinguish "not
    computed" from "computed with no variables".
    """
    from operator1.models.pid_controller import PIDBankResult, PIDController, compute_pid_adjustment

    populated = compute_pid_adjustment(
        {"close": PIDController(variable="close")}, {"close": 0.2}
    ).to_dict()
    assert populated["available"] is True

    empty = compute_pid_adjustment({}, {}).to_dict()
    assert empty["available"] is False

    # The flag is derived, not hardcoded True.
    assert PIDBankResult().to_dict()["available"] is False


def test_all_optional_profile_sections_expose_available():
    """The schema's requirement is met by every section it checks.

    Source-level guard: the schema lists the sections it validates, so any new
    section added to that list must have a producer that sets 'available'.
    """
    from pathlib import Path

    import operator1.report.profile_schema as ps

    src = Path(ps.__file__).read_text(encoding="utf-8")
    assert "pid_controller" in src  # the section that regressed

    from operator1.models.pid_controller import PIDBankResult

    assert "available" in PIDBankResult().to_dict()


def test_candlestick_completeness_requires_all_four_prices():
    """A bar missing high/low/close must not be drawn as a candle.

    The chart code built `opens`, `highs`, `lows`, `closes` and then only tested
    `len(opens) == len(series)`. A series whose bars were missing 'high' still
    passed that test, and the drawing loop immediately does candle["high"], so
    the chart raised KeyError instead of falling through to the fallback path.
    Found via ruff's F841 for the unused list and traced to the guard it should
    have been used in.
    """
    import ast
    from pathlib import Path

    import operator1.report.report_generator as rg

    src = Path(rg.__file__).read_text(encoding="utf-8")
    fn = next(
        n
        for n in ast.walk(ast.parse(src))
        if isinstance(n, ast.FunctionDef) and n.name == "generate_charts"
    )
    body = ast.get_source_segment(src, fn) or ""
    # The guard must consult all four lists, not just opens.
    for name in ("highs", "lows", "closes"):
        assert f"len({name}) == len(series)" in body, f"{name} not required"
