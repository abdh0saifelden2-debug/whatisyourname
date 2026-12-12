"""Pre-existing issue found by review: the survival triage is computed and ignored.

`operator1/analysis/survival_regime_controller.py` carries this comment at line 70:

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

What is actually true, measured:

    get_active_variables     call sites: 0
    get_priority_variables   call sites: 0
    is_variable_frozen       call sites: 0
    get_frozen_variables     call sites: 2  -- both are len(...) inside a log line
                                               (main.py:1765, backtest_runner.py:1894)

So the triage *classification* runs, is stored on the controller, and reaches
exactly one place: a log message reporting how many variables were frozen. Nothing
acts on "frozen". A variable the controller classifies as frozen (`frozen` =
"carry forward last value") is still forecast by every model, because no consumer
asks.

This is the same defect class as `SegmentPlan` and `n_real_obs`: a mechanism built
correctly, wired far enough to look used, and consumed by nothing that changes
behaviour. The difference here is that the repo already recorded it as a TODO
rather than discovering it silently -- so the honest result of this review is that
the recorded gap is real, and its scope is now precise.

Consequences, stated rather than assumed:

1. **The triage has no effect on compute cost.** Its stated purpose is "allocate
   computational resources" (its own docstring), and it allocates none: the
   frozen variables are still fitted by every model in the cascade.
2. **`_TRIAGE_TABLE` cannot be validated.** Because nothing consumes the result,
   no test can show the table's effect, and an entry changing from "active" to
   "frozen" moves only a log number.
3. **The log line is misleading in a specific way.** `frozen=24 vars` reads as
   "24 variables were not computed"; the truth is "24 variables were classified
   frozen and then computed anyway".

Why it is NOT fixed here: making "frozen" actually skip a model changes which
variables receive forecasts, which changes every downstream number -- profiles,
the ledger, band widths, the HF signal. That is a modelling change requiring its
own before/after gate, exactly like the five mega-cap threshold sites this session
deliberately left alone. Doing it inside a review commit would be the "silently
changing published numbers" mistake the repo has paid for before.

Next action if it is wanted: a plan of its own, gated on a before/after profile
comparison, with the decision of *what* frozen means for each model written down
first (carry forward is well-defined for a forecast value; it is not obvious for
an LSTM's training set).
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


def test_frozen_variables_are_only_counted_never_used() -> None:
    """The measured gap: `frozen` reaches a log line and nothing else.

    This is the test that documents the TODO's scope. If a future change makes
    `frozen` actually skip a model, this test SHOULD fail -- at which point the
    TODO can be deleted and the behaviour asserted in its place.
    """
    counts = _methods_called_in(_production_files())

    frozen = counts.get("get_frozen_variables", 0)
    assert frozen > 0, "get_frozen_variables is no longer called at all"

    # The two existing call sites are len(...) inside a log statement. If a third
    # appears, someone has started consuming the decision and this file must be
    # revisited rather than left asserting a gap that was closed.
    assert frozen <= 2, (
        f"get_frozen_variables now has {frozen} call sites -- the triage may have "
        "become effective; update this test and remove the TODO"
    )


def test_no_consumer_acts_on_the_active_or_priority_lists() -> None:
    """`get_active_variables` / `get_priority_variables` / `is_variable_frozen` are unused.

    They are the methods a caller would use to *act* on the triage. Zero call sites
    is the concrete evidence for "the triage allocates no resources".
    """
    counts = _methods_called_in(_production_files())

    for method in ("get_active_variables", "get_priority_variables", "is_variable_frozen"):
        assert counts.get(method, 0) == 0, (
            f"{method} now has call sites ({counts.get(method)}); the triage is being "
            "consumed, so the TODOs in this file and in the controller should be removed"
        )


def test_the_todo_is_still_accurate() -> None:
    """The recorded gap must not be silently dropped while it remains true.

    If someone removes the TODO without implementing it, this fails. If someone
    implements it, the consumer tests above fail first, which is the intended order:
    evidence before prose.
    """
    source = _CONTROLLER.read_text(encoding="utf-8")
    assert "TODO" in source and "reduced" in source, (
        "the controller's TODO about the 'reduced' model subset is gone; if it was "
        "implemented, the consumer tests above should now be failing instead"
    )
