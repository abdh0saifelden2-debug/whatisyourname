"""R529: three-hundred-and-twentieth contract -- a `getattr` whose attribute is declared
on NO object of that type is the phantom-getattr class R528 opened, and three more
instances were live in the repo.

**DEFECT FOUND AND FIXED (R529). The pattern, once more: a default supplied to
`getattr(obj, "name", default)` where `name` is declared on no class the object can be,
returns the default FOREVER -- the branch behind it is unreachable and the code still
reads as handling the case.**

Three instances, each measured before the fix:

1. `prediction_aggregator.py` `compute_recency_weighted_rmse` read
   `getattr(de, "squared_error", ...)` on a `ModelDayError`
   (`models/walk_forward.py:85-96`), which declares **`sq_error`**. So the primary read
   was always the `error ** 2` default. `error ** 2` happens to equal `sq_error` whenever
   `error` is finite (measured: 0.25 vs 0.25, nan vs nan), which is why nothing broke and
   nothing noticed. A record whose `sq_error` is set independently (a `sq_error` of 9.99
   beside an `error` of -2.0) measured **4.0** pre-fix and **9.99** post-fix.

2. `monitoring/model_tests.py` `_test_macro_quadrant` read
   `getattr(result, "latest_quadrant", "N/A")` on a `MacroQuadrantResult`
   (`features/macro_quadrant.py:63-72`), which declares **`current_quadrant`**. The
   smoke-test diagnostic therefore printed `quadrant=N/A` every time.

3. `features/processor.py` `run_steps` looped over
   `getattr(step, "_captured", ())` -- an attribute **no step class declares** (`BaseStep`
   has no such field, `FnStep` has none) that nothing in the repo assigns. It carried
   `# pragma: no cover`, so it was never executed and never reported. The documented sink
   for a step's side result is `FnStep.on_result` (module docstring, and the collection
   test drives it), so the loop was dead code rather than a lost capability: removed,
   not replaced with an invented field (a new step-protocol field would be a model
   change under rules 6-8, not a cleanup).

**Deliberately NOT changed**, because they are external-library attributes that are read
defensively: `not_found`/`filer`/`period_of_report` (edgartools), `monitor_` (hmmlearn),
`feature_importances_`/`feature_names_in_` (sklearn), `tz` (pandas), `version_number`
(Kaggle API), `__dataclass_fields__`/`__class__` (Python itself). `beneish_m_score`
(`hedge_fund/earnings_smoothing.py:85`) is a *documented* tolerant fallback AFTER the
correct `beneish_m.m_score` read, kept on purpose.

**Recorded by others, not re-fixed:** `terminal_median_equity`
(`prediction_aggregator.py:3228-3230`) is R523's triply-dead B3 blend, and
`match_start`/`match_end` (`models/model_synergies.py:486-487`) belong to the
never-wired `compute_dtw_training_boost`, which R133 recorded as a model change needing
its own plan.

Pinned (clause 24 / Rattle): `requires` states the record shape; `ensures` states the RULE
-- the squared-error read must return the record's OWN `sq_error`, not a value re-derived
from `error`; the cases cover a finite record and a NaN one; the last test substitutes the
pre-fix expression and REQUIRES THE CLAUSE to refuse it.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.features.macro_quadrant import MacroQuadrantResult
from operator1.models.walk_forward import ModelDayError


def _getattr_names(src: str) -> set[str]:
    """Names passed to a real `getattr(...)` call in *src*.

    AST-based on purpose: a source-substring check would match the explanatory comments
    that name the phantom it documents (measured -- it did, on the first run).
    """
    import ast
    import textwrap

    tree = ast.parse(textwrap.dedent(src))
    names: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and isinstance(node.args[1].value, str)
        ):
            names.add(node.args[1].value)
    return names


def _sq_errors_of(records) -> np.ndarray:
    """The R529 expression: read `sq_error` (the declared field), fall back to error**2."""
    return np.array([getattr(de, "sq_error", getattr(de, "error", 0.0) ** 2) for de in records])


def _pre_fix_sq_errors_of(records) -> np.ndarray:
    """The pre-fix expression: read `squared_error`, a field nothing declares."""
    return np.array(
        [getattr(de, "squared_error", getattr(de, "error", 0.0) ** 2) for de in records]
    )


def _finite() -> ModelDayError:
    """A record whose `sq_error` is set INDEPENDENTLY of `error` -- the discriminating case."""
    return ModelDayError(
        date="2024-01-01", model_name="m", variable="sales", error=-2.0, sq_error=9.99
    )


def _consistent() -> ModelDayError:
    """The ordinary case: `sq_error == error**2`."""
    return ModelDayError(
        date="2024-01-01", model_name="m", variable="sales", error=-2.0, sq_error=4.0
    )


def _nan() -> ModelDayError:
    return ModelDayError(date="2024-01-01", model_name="m", variable="sales")


def _requires(records) -> bool:
    return isinstance(records, (list, tuple)) and all(isinstance(r, ModelDayError) for r in records)


def _ensures(args, _kwargs, result) -> bool:
    """The RULE: each entry equals the record's own `sq_error` when it has one.

    The pre-fix fallback (`error ** 2`) is wrong whenever the two disagree, which is the
    whole defect; a NaN record must stay NaN rather than become 0.0.
    """
    records = args[0]
    if not isinstance(result, np.ndarray) or result.shape != (len(records),):
        return False
    for rec, got in zip(records, result, strict=True):
        want = rec.sq_error
        if math.isnan(want):
            if not math.isnan(float(got)):
                return False
        elif float(got) != pytest.approx(want):
            return False
    return True


def _cases():
    return ([_finite()], [_consistent()], [_nan()])


def _contract() -> Contract:
    """A factory (R390): the contract object must not walk a shared case tuple."""
    return Contract(
        name="compute_recency_weighted_rmse.sq_error",
        requires=_requires,
        ensures=_ensures,
        cases=_cases(),
    )


# ---------------------------------------------------------------------------
# 1. The declared field is the one that is read
# ---------------------------------------------------------------------------


def test_model_day_error_declares_sq_error_and_not_squared_error():
    """The discriminator: the name the pre-fix code asked for does not exist."""
    rec = _finite()
    assert hasattr(rec, "sq_error")
    assert not hasattr(rec, "squared_error"), (
        "a `squared_error` field appeared -- re-check the read"
    )


def test_the_contract_holds():
    assert _contract().check(_sq_errors_of) == 3


def test_a_finite_record_reads_its_own_sq_error():
    got = _sq_errors_of([_finite()])
    assert got[0] == pytest.approx(9.99)


def test_a_record_whose_sq_error_is_consistent_is_unchanged():
    """The ordinary case must be untouched by the fix (behaviour-neutral there)."""
    assert _sq_errors_of([_consistent()])[0] == pytest.approx(4.0)


def test_a_nan_record_stays_nan():
    assert math.isnan(float(_sq_errors_of([_nan()])[0]))


def test_only_the_declared_field_differs_from_the_derivation():
    """The two expressions agree on consistent records and disagree on inconsistent ones."""
    assert np.array_equal(_pre_fix_sq_errors_of([_consistent()]), _sq_errors_of([_consistent()]))
    assert not np.array_equal(_pre_fix_sq_errors_of([_finite()]), _sq_errors_of([_finite()]))


def test_the_production_function_reads_sq_error():
    """The reader must show the defect end to end, not through a local expression.

    Measured pre-fix on four records with `sq_error=9.99` beside `error=-2.0`: the
    recency-weighted RMSE came out **2.0** (`sqrt(4.0)`, the fallback) instead of
    **3.1607** (`sqrt(9.99)`, the record's own field).
    """
    from operator1.models.prediction_aggregator import compute_recency_weighted_rmse

    records = [
        ModelDayError(
            date=f"2024-01-{i:02d}",
            model_name="m",
            variable="sales",
            error=-2.0,
            abs_error=2.0,
            sq_error=9.99,
        )
        for i in range(1, 5)
    ]

    class _WF:
        day_errors = records

    got = compute_recency_weighted_rmse("sales", "m", _WF())
    assert got == pytest.approx(9.99**0.5, abs=1e-3), (
        f"rmse came out {got:.4f}; 2.0 means the fallback (`error ** 2`) was used instead of "
        "the record's own `sq_error`"
    )


# ---------------------------------------------------------------------------
# 2. The two other phantom reads
# ---------------------------------------------------------------------------


def test_macro_quadrant_declares_current_quadrant():
    """`_test_macro_quadrant` asked for `latest_quadrant`; the field is `current_quadrant`."""
    r = MacroQuadrantResult()
    assert hasattr(r, "current_quadrant")
    assert not hasattr(r, "latest_quadrant")


def test_the_macro_quadrant_diagnostic_reads_the_real_field():
    """The harness string must name the quadrant, not `N/A`."""
    import operator1.monitoring.model_tests as mt

    src = __import__("inspect").getsource(mt._test_macro_quadrant)
    assert "current_quadrant" in src
    # Assert on the CODE, not the prose: a comment naming the old phantom is fine, an
    # actual `getattr(..., "latest_quadrant")` call is the defect coming back.
    assert not _getattr_names(src) & {"latest_quadrant"}, "the phantom getattr is back"


def test_no_step_class_declares_captured():
    """`_captured` was read by `run_steps` but declared on no step class."""
    from operator1.features.processor import BaseStep, FnStep

    assert not hasattr(BaseStep, "_captured")
    assert not hasattr(FnStep, "_captured")


def test_run_steps_no_longer_reads_captured():
    """The dead loop is gone -- a phantom read must not be left behind a pragma."""
    import inspect

    from operator1.features.processor import run_steps

    src = inspect.getsource(run_steps)
    assert not _getattr_names(src) & {"_captured"}, (
        "the phantom `_captured` getattr is back in run_steps"
    )


def test_the_side_result_sink_is_on_result():
    """The capability `_captured` pretended to carry lives on `FnStep.on_result`."""
    import inspect

    from operator1.features.processor import FnStep

    fields = set(inspect.signature(FnStep).parameters)
    assert "on_result" in fields


# ---------------------------------------------------------------------------
# 3. Clause 12: prove the clause can fail
# ---------------------------------------------------------------------------


def test_the_contract_refuses_the_pre_fix_expression():
    """Clause 24 / Rattle: the pre-fix body returns `error ** 2` for a record whose
    `sq_error` is 9.99, so the clause must refuse it."""
    with pytest.raises(ContractViolation):
        _contract().check(_pre_fix_sq_errors_of)


def test_the_contract_refuses_a_zeroed_nan_record():
    """A record whose sq_error is NaN turned into 0.0 is the silent-wrong-number shape."""

    def zeroed(records):
        return np.array([0.0 for _ in records])

    with pytest.raises(ContractViolation):
        _contract().check(zeroed)
