"""The survival triage was computed and ignored -- **now enforced (F09)**.

STATUS: the `frozen` half of this gap is CLOSED. The tier-3 "reduced model
subset" half remains OPEN. Both are recorded below, because conflating them
would overstate what was fixed.

--------------------------------------------------------------------------------
PART 1 -- what was true when the gap was found (historical record, kept)
--------------------------------------------------------------------------------

`operator1/analysis/survival_regime_controller.py` carried this comment at line 70:

    # TODO: Tier 3 in company_survival and extreme_survival should enforce
    # "reduced" model subset (Kalman + baseline only, skip LSTM/transformer/tree)
    # per the architecture spec.  Currently all models run for Tier 3 "active".

Reviewing it properly produced a sharper statement than the TODO makes, and
corrected two of my own wrong guesses along the way:

* I first claimed `SurvivalRegimeController` is never constructed. **Wrong** --
  `main.py:1750` calls `SurvivalRegimeController.from_cache(cache)`, and
  `from_cache` really does build the triage
  (`controller.triage = triage_variables(...)`). A grep for `ClassName(` missed it
  because the classmethod is the entry point.
* I then claimed `triage_variables` has no consumers. **Wrong in the same way** --
  it is called from `from_cache`.

What was actually true, measured:

    get_active_variables     call sites: 0
    get_priority_variables   call sites: 0
    is_variable_frozen       call sites: 0
    get_frozen_variables     call sites: 2  -- both are len(...) inside a log line
                                               (main.py:1765, backtest_runner.py:1894)

So the triage *classification* ran, was stored on the controller, and reached
exactly one place: a log message reporting how many variables were frozen. Nothing
acted on "frozen". A variable the controller classified as frozen (`frozen` =
"carry forward last value") was still forecast by every model, because no consumer
asked.

Consequences, stated rather than assumed (all three have since been addressed):

1. **The triage had no effect on compute cost.** Its stated purpose is "allocate
   computational resources" (its own docstring), and it allocated none.
2. **`_TRIAGE_TABLE` could not be validated.** Because nothing consumed the result,
   no test could show the table's effect, and an entry changing from "active" to
   "frozen" moved only a log number.
3. **The log line was misleading in a specific way.** `frozen=24 vars` read as
   "24 variables were not computed"; the truth was "24 variables were classified
   frozen and then computed anyway".

This is the same defect class as `SegmentPlan` and `n_real_obs`: a mechanism built
correctly, wired far enough to look used, and consumed by nothing that changes
behaviour.

--------------------------------------------------------------------------------
PART 2 -- how it was closed, and what is still open
--------------------------------------------------------------------------------

**CLOSED (frozen).** `plans/f09-frozen-variable-enforcement-plan.md`. The design
did *not* need a new modelling decision: the repo had already written down what
frozen means, in `get_frozen_variables`' own docstring -- *"Return variables that
should carry forward last value."* `run_forecasting` now reads the triage through a
`survival_controller` parameter, carries each frozen variable forward with
`fit_baseline(method="last")`, and skips the cascade for it. The gate is opt-in via
`forecasting.survival_triage` (default `"off"`), so the default path is
byte-identical -- asserted in `tests/test_frozen_enforcement.py`.

The claims in PART 1 that this closed, each now asserted rather than asserted-about:
- (1) frozen variables are no longer fitted at all;
- (2) `_TRIAGE_TABLE` is now observable -- `test_frozen_enforcement.py` asserts the
  exact six tier4/tier5 names, so a table edit changes a test outcome;
- (3) the count is joined by `frozen_enforced` and `n_frozen_carried_forward`, so
  "classified" and "actually skipped" are distinguishable.

**STILL OPEN (tier 3 reduced subset).** In `company_survival` and
`extreme_survival`, tier 3 remains `"active"`, so it runs the full cascade, where
the architecture spec calls for Kalman + baseline only. Enforcing `frozen` does not
cover this: tier 3 is not frozen, it is active with a narrower model set. That
needs a per-tier model restriction and its own before/after gate, and the
controller comment now says so explicitly.

The tests below are split along that same line: enforcement is asserted for the
frozen half, and the *remaining* gap is asserted to still be recorded, so neither
half can be silently overstated.
"""

from __future__ import annotations

import ast
import pathlib

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_CONTROLLER = _REPO_ROOT / "operator1" / "analysis" / "survival_regime_controller.py"


def _methods_called_in(paths: list[pathlib.Path]) -> dict[str, int]:
    """Count attribute call sites per method name across *paths*."""
    counts: dict[str, int] = {}
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                counts[node.func.attr] = counts.get(node.func.attr, 0) + 1
    return counts


def _production_files() -> list[pathlib.Path]:
    return [
        p
        for p in _REPO_ROOT.rglob("*.py")
        if ".venv" not in p.parts
        and "cache" not in p.parts
        and "__pycache__" not in p.parts
        and p.parts[-2:-1] != ("tests",)
    ]


def test_the_controller_is_actually_constructed() -> None:
    """Correcting my own first claim: it IS constructed, via a classmethod.

    `SurvivalRegimeController.from_cache(...)` is the entry point, which a grep for
    `ClassName(` does not find. This test pins the fact so the review's correction
    is not lost.
    """
    source = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in _production_files())
    assert "SurvivalRegimeController.from_cache(" in source, (
        "the controller is no longer constructed anywhere; the triage would be dead"
    )


def test_from_cache_builds_the_triage() -> None:
    """The classification is computed and stored, not merely declared."""
    source = _CONTROLLER.read_text(encoding="utf-8")
    body = source[source.index("def from_cache") :]
    assert "triage_variables(" in body, (
        "from_cache no longer builds the triage; the controller's frozen/active "
        "lists would be empty"
    )


def test_frozen_variables_are_now_acted_on_not_only_counted() -> None:
    """The gap that F09 closed: `frozen` used to reach a log line and nothing else.

    This test previously asserted `frozen <= 2` call sites -- i.e. it *documented*
    the gap, and its own docstring said it SHOULD fail once the gap was closed.
    It did fail when the enforcement landed, which is the intended order: evidence
    before prose. It is now inverted rather than deleted, so the closure is
    recorded as a checked fact instead of a claim in a commit message.

    `run_forecasting` reads `get_frozen_variables()` to build the frozen set that
    `_forecast_single_variable` consults, which is the consumer that did not exist.
    """
    counts = _methods_called_in(_production_files())

    frozen = counts.get("get_frozen_variables", 0)
    assert frozen > 0, "get_frozen_variables is no longer called at all"

    # The gate must be read where the decision is made, not only where it is
    # reported. Counting call sites alone would pass on the old code, so this
    # checks the consumer directly.
    forecasting = (_REPO_ROOT / "operator1" / "models" / "forecasting.py").read_text(
        encoding="utf-8"
    )
    assert "get_frozen_variables()" in forecasting, (
        "the forecasting cascade no longer consults the triage; this is exactly the "
        "F09 regression -- a classification that nothing consumes"
    )
    assert "frozen_vars" in forecasting, "the frozen set no longer reaches the cascade"

    # The reporter (`main.py`, `backtest_runner.py`) is honest about enforcement
    # now, so the count no longer stands alone.
    controller = _CONTROLLER.read_text(encoding="utf-8")
    assert "frozen_enforced" in controller, (
        "the profile no longer distinguishes 'classified frozen' from 'carried forward'"
    )


def test_no_consumer_acts_on_the_active_or_priority_lists() -> None:
    """The *remaining* half of the gap, still true.

    `get_active_variables` / `get_priority_variables` / `is_variable_frozen` have
    zero call sites. That is correct for the frozen half of F09 -- enforcement goes
    through `get_frozen_variables` -- but it is also the evidence that the tier-3
    "reduced model subset" item is still unimplemented: a caller restricting a tier
    to Kalman + baseline would need to ask which variables and how. Recorded here so
    the open item stays visible rather than being assumed closed by the frozen fix.
    """
    counts = _methods_called_in(_production_files())

    for method in ("get_active_variables", "get_priority_variables", "is_variable_frozen"):
        assert counts.get(method, 0) == 0, (
            f"{method} now has call sites ({counts.get(method)}). If this is the tier-3 "
            "reduced-subset work, update the controller comment (the tier-3 half of the "
            "TODO) as well as this test."
        )


def test_the_tier3_reduced_subset_gap_is_still_recorded() -> None:
    """The open half must not be silently dropped, and not silently 'closed' either.

    F09 closed the `frozen` half. It did NOT implement the tier-3 reduced model
    subset: tier 3 stays `"active"` in every survival regime, so it still runs the
    full cascade. The controller comment must keep saying so -- if it claims the whole
    TODO is done, this fails, because the claim would be false.
    """
    source = _CONTROLLER.read_text(encoding="utf-8")
    assert "reduced" in source, (
        "the controller no longer mentions the 'reduced' model subset; if the tier-3 "
        "half was implemented, assert the behaviour instead of removing the note"
    )
    assert "Still open" in source, (
        "the controller comment lost the explicit 'Still open' marker for the tier-3 "
        "half, which makes the closed frozen half look like the whole job"
    )
    # And the tier-3 entries really are still 'active', so the note is accurate.
    assert '"company_survival": {1: "priority", 2: "priority", 3: "active"' in source, (
        "tier 3 is no longer 'active' in company_survival -- the reduced-subset note "
        "may now be obsolete, in which case update it deliberately"
    )
