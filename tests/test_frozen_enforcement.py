"""The survival triage must actually enforce `frozen` (F09).

F09 in `RESEARCH_STATE.md`. `SurvivalRegimeController` classifies every variable
``active`` / ``priority`` / ``frozen``, stores the classification, and -- until this
change -- exactly one consumer read it: two ``len(...)`` calls inside a log line.
Measured before the fix:

    get_active_variables     call sites: 0
    get_priority_variables   call sites: 0
    is_variable_frozen       call sites: 0
    get_frozen_variables     call sites: 2  -- both len(...) in a log line

So a variable the triage called "frozen" was fitted by the entire cascade anyway,
and the log line ``frozen=6 vars`` was misleading in a checkable way: it read as
"6 variables were not computed" when the truth was "6 variables were classified
frozen and then computed by every model".

The design decision was already made by the repo, not by this change:
``get_frozen_variables``' own docstring says *"Return variables that should carry
forward last value."* Enforcing that is what these tests cover.

Two things they must prove, and one trap they must record:

1. **The default is inert.** ``survival_controller=None``, an absent config key,
   and ``survival_triage: "off"`` all leave the run byte-identical. This is the
   non-destruction guarantee -- the gate changes which variables get forecasts.
2. **Enabled means enforced.** A frozen variable is carried forward from its last
   observed value, is reported in ``frozen_carried_forward``, and is NOT counted
   as a model failure.
3. **The trap:** ``bool("false")`` is ``True``. A config value of ``"false"`` read
   naively would silently *enable* a gate that alters published numbers. The
   parity of "off" spellings is asserted here because this repo has already paid
   for that exact mistake once (the inverted Altman thresholds).
"""

from __future__ import annotations

import pathlib
import re

import numpy as np
import pandas as pd
import pytest

from operator1.models.forecasting import ForecastResult, run_forecasting

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_CONFIG = _REPO_ROOT / "config" / "global_config.yml"

# `fast` mode keeps these tests quick. It also gives the strongest contrast: with
# fast mode on, tier4/5 normally take the fast ensemble, so a switch to
# `baseline_last` can only be the gate.
_FAST_CFG = {"forecasting": {"mode": "fast", "fast_ensemble_tiers": [3, 4, 5]}}


class _StubController:
    """The two attributes `run_forecasting` actually reads off the controller."""

    def __init__(self, regime: str, frozen: list[str]) -> None:
        self.current_regime = regime
        self._frozen = list(frozen)

    def get_frozen_variables(self) -> list[str]:
        return list(self._frozen)


def _cache(periods: int = 300) -> pd.DataFrame:
    """A cache holding a tier3, a tier4 and a tier5 variable."""
    rng = np.random.default_rng(7)
    idx = pd.date_range("2023-01-01", periods=periods, freq="D")
    ret = rng.normal(0, 0.012, periods)
    return pd.DataFrame(
        {
            "close": 100 * np.exp(np.cumsum(ret)),
            "return_1d": ret,
            "gross_margin": np.linspace(0.42, 0.51, periods),
            "net_margin": np.linspace(0.18, 0.23, periods),
            "revenue": np.linspace(1.0e9, 1.3e9, periods),
        },
        index=idx,
    )


def _run(monkeypatch, *, controller=None, triage=None, variables=None):
    """Run the cascade with a patched `forecasting` config block."""
    cfg = {k: dict(v) if isinstance(v, dict) else v for k, v in _FAST_CFG.items()}
    if triage is not None:
        cfg["forecasting"]["survival_triage"] = triage
    monkeypatch.setattr("operator1.config_loader.get_global_config", lambda: cfg)
    cache, result = run_forecasting(
        _cache(),
        variables=variables if variables is not None else ["close", "gross_margin", "net_margin"],
        survival_controller=controller,
        random_state=42,
        enable_burnout=False,
    )
    return cache, result


# ---------------------------------------------------------------------------
# 1. The default must be inert
# ---------------------------------------------------------------------------


def test_absent_key_leaves_the_gate_off(monkeypatch) -> None:
    """No config key and no controller: nothing is carried forward."""
    _, result = _run(monkeypatch)
    assert result.frozen_carried_forward == []
    assert result.frozen_enforced is False
    for var in ("gross_margin", "net_margin"):
        assert result.model_used[var] != "baseline_last", (
            f"{var} was carried forward with the gate off -- the change is not opt-in"
        )


def test_off_string_keeps_the_gate_off(monkeypatch) -> None:
    """Explicit "off" with a controller supplied must still do nothing."""
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage="off")
    assert result.frozen_enforced is False
    assert result.model_used["gross_margin"] != "baseline_last"


def test_off_is_byte_identical_to_no_controller(monkeypatch) -> None:
    """The non-destruction guarantee, asserted on the whole output.

    Not "close enough" and not "the same model was used": every forecast, every
    model assignment, and every recorded metric must match exactly when the gate
    is off, because the gate changes which variables receive forecasts and this is
    what makes it safe to ship off by default. A tolerance here would hide exactly
    the kind of drift the gate could introduce.
    """
    ctrl = _StubController("company_survival", ["gross_margin", "net_margin"])
    variables = ["close", "gross_margin", "net_margin"]

    _, no_ctrl = _run(monkeypatch, controller=None, variables=variables)
    _, off = _run(monkeypatch, controller=ctrl, triage="off", variables=variables)

    assert off.frozen_enforced is False
    assert off.frozen_carried_forward == []
    assert off.forecasts == no_ctrl.forecasts, "forecasts moved with the gate off"
    assert off.model_used == no_ctrl.model_used, "model assignment moved with the gate off"
    assert off.model_failed_kalman == no_ctrl.model_failed_kalman
    assert off.model_failed_lstm == no_ctrl.model_failed_lstm
    assert off.model_failed_tree == no_ctrl.model_failed_tree

    def _metrics(r):
        return sorted(
            (m.variable, m.model_name, repr(m.mae), repr(m.rmse), bool(m.fitted)) for m in r.metrics
        )

    assert _metrics(off) == _metrics(no_ctrl), "recorded metrics moved with the gate off"


def test_enabled_but_empty_frozen_set_is_a_noop(monkeypatch) -> None:
    """`normal` regime freezes nothing, so the gate cannot alter a run.

    Recorded because `frozen_enforced` must stay False here: "the gate ran and
    skipped nothing" is a different fact from "the gate skipped things".
    """
    ctrl = _StubController("normal", [])
    _, result = _run(monkeypatch, controller=ctrl, triage="frozen")
    assert result.frozen_carried_forward == []
    assert result.frozen_enforced is False
    assert result.model_used["gross_margin"] != "baseline_last"


def test_enabled_without_a_controller_is_inert(monkeypatch) -> None:
    """The gate needs a triage source; enabling it alone must not guess one."""
    _, result = _run(monkeypatch, controller=None, triage="frozen")
    assert result.frozen_carried_forward == []
    assert result.frozen_enforced is False


# ---------------------------------------------------------------------------
# 2. Enabled means enforced
# ---------------------------------------------------------------------------


def test_frozen_variable_is_carried_forward(monkeypatch) -> None:
    """The core claim: a frozen variable is not fitted, it carries forward."""
    cache = _cache()
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage="frozen", variables=["gross_margin"])

    assert result.frozen_carried_forward == ["gross_margin"]
    assert result.frozen_enforced is True
    assert result.model_used["gross_margin"] == "baseline_last"

    # Carry-forward means the last observed value, not a model's opinion of it.
    expected = float(cache["gross_margin"].dropna().iloc[-1])
    assert result.forecasts["gross_margin"]["1d"] == pytest.approx(expected, rel=1e-9)
    assert result.forecasts["gross_margin"]["5d"] == pytest.approx(expected, rel=1e-9)


def test_frozen_variable_is_not_counted_as_a_failure(monkeypatch) -> None:
    """A variable skipped by policy did not fail.

    Folding it into model_failed_* would corrupt the failure counters and every
    consumer of them -- and would make a deliberate skip indistinguishable from a
    genuine model error.
    """
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage="frozen", variables=["gross_margin"])
    assert result.model_failed_kalman is False
    assert result.model_failed_garch is False
    assert result.model_failed_var is False
    assert result.model_failed_lstm is False
    assert result.model_failed_tree is False


def test_non_frozen_variables_are_untouched(monkeypatch) -> None:
    """The gate must be surgical: only the named variables change."""
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, off = _run(monkeypatch, controller=ctrl, triage="off")
    _, on = _run(monkeypatch, controller=ctrl, triage="frozen")

    assert on.model_used["gross_margin"] == "baseline_last"
    assert off.model_used["gross_margin"] != "baseline_last"
    # `net_margin` is tier4 too, but not in this triage's frozen set.
    assert on.model_used["net_margin"] == off.model_used["net_margin"]
    assert on.forecasts["net_margin"] == pytest.approx(off.forecasts["net_margin"])


def test_gate_fires_for_tier4_even_in_fast_mode(monkeypatch) -> None:
    """Regression: the gate was silently dead for tier3+ variables in fast mode.

    The final/fast-mode design check. `_forecast_single_variable` has a
    fast-ensemble branch that **returns**, so a frozen check placed after it can
    never run for a tier3/4/5 variable -- and all six triage-frozen variables are
    tier4/tier5. My first implementation had exactly that bug: `frozen_enforced`
    came back True (the gate was on) while `frozen_carried_forward` stayed empty
    (nothing was skipped), which is the worst shape of failure -- a gate
    reporting success while doing nothing.

    `_FAST_CFG` puts 3/4/5 in `fast_ensemble_tiers`, so this asserts the gate
    wins over the fast path.
    """
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage="frozen", variables=["gross_margin"])
    assert result.frozen_carried_forward == ["gross_margin"], (
        "the frozen branch did not run -- it is probably placed after a returning "
        "branch again (fast ensemble, distributional, or burnout)"
    )
    assert result.model_used["gross_margin"] == "baseline_last"


def test_frozen_enforcement_and_carried_forward_agree(monkeypatch) -> None:
    """`frozen_enforced` must never be True while nothing was carried forward.

    That combination is the signature of the ordering bug above: the gate claims
    to be active but skipped no variable. It can only arise when a frozen
    variable's result never reaches the merge, so it is worth pinning directly.
    """
    ctrl = _StubController("company_survival", ["gross_margin", "net_margin"])
    _, result = _run(
        monkeypatch,
        controller=ctrl,
        triage="frozen",
        variables=["gross_margin", "net_margin"],
    )
    assert result.frozen_enforced is True
    assert set(result.frozen_carried_forward) == {"gross_margin", "net_margin"}
    assert result.model_used["gross_margin"] == "baseline_last"
    assert result.model_used["net_margin"] == "baseline_last"


def test_frozen_metrics_record_a_forecast(monkeypatch) -> None:
    """F02's fix reads `ModelMetrics.forecast` for between-model variance.

    If the carry-forward record left `forecast` unset it would be silently dropped
    from BMA instead of contributing a carry-forward opinion, which would look
    like "the model had nothing to say" rather than "policy froze this variable".
    """
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage="frozen", variables=["gross_margin"])
    met = next(
        m
        for m in result.metrics
        if m.variable == "gross_margin" and m.model_name == "baseline_last"
    )
    assert met.forecast, "the frozen record carries no forecast"
    assert set(met.forecast) == {"1d", "5d", "21d", "252d"}
    assert met.fitted is True


# ---------------------------------------------------------------------------
# 3. The `bool("false")` trap
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("spelling", ["false", "False", "FALSE", "no", "off", ""])
def test_falsy_spellings_disable_the_gate(monkeypatch, spelling: str) -> None:
    """A YAML "false" must NOT enable a gate that changes published numbers.

    `bool("false")` is `True`, so a naive read would turn the gate on for every
    one of these spellings. That is the same failure mode as the inverted Altman
    thresholds (F07) -- a config value that appears to disable something and does
    the opposite.
    """
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage=spelling)
    assert result.frozen_enforced is False, f"{spelling!r} enabled the gate"
    assert result.frozen_carried_forward == []


@pytest.mark.parametrize("spelling", ["frozen", "on", "true", "yes", "FROZEN"])
def test_truthy_spellings_enable_the_gate(monkeypatch, spelling: str) -> None:
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage=spelling, variables=["gross_margin"])
    assert result.frozen_enforced is True, f"{spelling!r} did not enable the gate"
    assert result.frozen_carried_forward == ["gross_margin"]


def test_unknown_value_disables_and_says_so(monkeypatch) -> None:
    """An unrecognised value must not be guessed at, and must not be silent."""
    ctrl = _StubController("company_survival", ["gross_margin"])
    _, result = _run(monkeypatch, controller=ctrl, triage="maybe", variables=["gross_margin"])
    assert result.frozen_enforced is False

    source = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(encoding="utf-8")
    assert "is not a recognised value" in source, (
        "an unrecognised survival_triage value disables the gate silently"
    )


# ---------------------------------------------------------------------------
# 4. Config and observability requirements
# ---------------------------------------------------------------------------


def test_config_key_exists() -> None:
    assert re.search(r"^\s*survival_triage:", _CONFIG.read_text(encoding="utf-8"), re.M), (
        "config/global_config.yml no longer declares forecasting.survival_triage"
    )


def test_gate_is_opt_in_in_the_shipped_config() -> None:
    """The shipped default must be off: enabling it changes which variables get
    forecasts, and that is not a decision a default should make for the user."""
    text = _CONFIG.read_text(encoding="utf-8")
    assert re.search(r'^\s*survival_triage:\s*["\']?off["\']?\s*$', text, re.M), (
        "the shipped survival_triage default is no longer 'off'"
    )


def test_result_reports_enforcement_separately_from_classification() -> None:
    """`ForecastResult` must carry both facts, or the report cannot tell them apart."""
    result = ForecastResult()
    assert result.frozen_carried_forward == []
    assert result.frozen_enforced is False


def test_profile_dict_is_honest_when_never_enforced() -> None:
    """A controller that never reached a forecasting run reports "classified only".

    `to_profile_dict` cannot know whether the gate ran, so it must not claim the
    variables were skipped -- that would reintroduce the original misleading
    report in the opposite direction.
    """
    from operator1.analysis.survival_regime_controller import SurvivalRegimeController

    ctrl = SurvivalRegimeController()
    ctrl.triage = __import__(
        "operator1.analysis.survival_regime_controller", fromlist=["triage_variables"]
    ).triage_variables("company_survival", ["gross_margin", "close"])
    profile = ctrl.to_profile_dict()
    assert profile["n_frozen_variables"] == 1
    assert profile["frozen_enforced"] is False
    assert profile["n_frozen_carried_forward"] == 0


def test_enforcement_outcome_reaches_the_profile(monkeypatch) -> None:
    """The full chain: forecasting -> controller method -> report field.

    `main.py` calls `apply_enforcement_outcome(forecast_result)` before building
    the profile. This drives a real result through a real controller so the
    reported numbers are the enforced ones, not the defaults -- otherwise the
    report would claim "classified only" while variables really were carried
    forward.
    """
    from operator1.analysis.survival_regime_controller import SurvivalRegimeController

    ctrl = _StubController("company_survival", ["gross_margin", "net_margin"])
    _, result = _run(
        monkeypatch, controller=ctrl, triage="frozen", variables=["gross_margin", "net_margin"]
    )

    real = SurvivalRegimeController()
    real.apply_enforcement_outcome(result)
    profile = real.to_profile_dict()
    assert profile["frozen_enforced"] is True
    assert profile["n_frozen_carried_forward"] == 2


def test_enforcement_outcome_tolerates_a_missing_result() -> None:
    """`forecast_result` is None when stage 4 fails; the pipeline must not crash.

    Stage 4 catches its own failures and logs a warning, so by report time there
    may be no result at all. The report then says "not enforced", which is true.
    """
    from operator1.analysis.survival_regime_controller import SurvivalRegimeController

    ctrl = SurvivalRegimeController()
    ctrl.apply_enforcement_outcome(None)  # must not raise
    profile = ctrl.to_profile_dict()
    assert profile["frozen_enforced"] is False
    assert profile["n_frozen_carried_forward"] == 0


def test_report_renders_enforcement_state() -> None:
    """The generated report must distinguish the two states in words.

    A reader of the report cannot see `frozen_enforced` directly; the table has to
    say it. Both branches are rendered here so neither can silently disappear.
    """
    from operator1.report.report_generator import _build_unified_survival_system_section

    for enforced, expected in ((True, "Carried Forward"), (False, "classified only")):
        text = _build_unified_survival_system_section(
            {
                "unified_survival_system": {
                    # Required: without it the section returns "not available"
                    # and the enforcement row is never reached. `to_profile_dict`
                    # sets this, so a fixture omitting it tests nothing.
                    "available": True,
                    "current_regime": "company_survival",
                    "is_survival": True,
                    "regime_label": "company_survival",
                    "n_active_variables": 24,
                    "n_frozen_variables": 6,
                    "frozen_enforced": enforced,
                    "n_frozen_carried_forward": 6 if enforced else 0,
                    "active_horizons": ["1d"],
                    "primary_horizon": "252d",
                }
            }
        )
        assert expected in text, f"report did not render {expected!r} for enforced={enforced}"


# ---------------------------------------------------------------------------
# 5. Make `_TRIAGE_TABLE` observable (the reason F09 mattered)
# ---------------------------------------------------------------------------


def test_triage_table_freezes_exactly_tiers_4_and_5_in_survival() -> None:
    """Asserted by NAME, not count, so a table edit cannot slip through.

    Before this change the table could not be validated at all: nothing consumed
    it, so moving an entry from "active" to "frozen" changed only a log number.
    Naming the six variables is what makes the table observable behaviour.
    """
    from operator1.analysis.survival_regime_controller import triage_variables
    from operator1.models.forecasting import _load_tier_variables

    tier_map = _load_tier_variables()
    all_vars = [v for tier in tier_map.values() for v in tier]
    expected = {
        "gross_margin",
        "operating_margin",
        "net_margin",
        "revenue",
        "pe_ratio_calc",
        "ev_to_ebitda",
    }

    assert set(triage_variables("company_survival", all_vars).frozen_variables) == expected
    assert set(triage_variables("extreme_survival", all_vars).frozen_variables) == expected
    assert triage_variables("normal", all_vars).frozen_variables == []
    # Tier 1 variables are priority, and priority is a subset of active.
    r = triage_variables("company_survival", all_vars)
    assert "cash_and_equivalents" in r.priority_variables
    assert "cash_and_equivalents" in r.active_variables
