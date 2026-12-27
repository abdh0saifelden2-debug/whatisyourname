"""The diagnostics report what actually went wrong — ported where a donor exists.

Context: `plans/test-instrumentation-qlib-port-plan.md`. The operator asked for Qlib's
reference before anything was built, and the research changed the design:

* **Qlib has no skip gatekeeping** — no hook, no registry, no audit flag. It solves the
  problem structurally (real `tmp_path` fixtures, `collect_ignore` for platform
  impossibilities, and CI running the suite twice by marker). So my invented skip-audit
  registry was deleted as a weaker idea, and `tests/pytest.ini` + the two-pass CI replace it.
* **One piece IS ported directly**: `call_try_kwargs`, from Qlib `utils/mod.py:237-243`
  (`init_instance_by_config`), which calls with optional kwargs and degrades on `TypeError`
  rather than masking with a default.
* **The rest are diagnostics**, kept because each corresponds to a real mistake made here
  (`start_index` vs `start_idx`, `float(dict)`, `bar.open` on a non-list, wrong kwarg names).

Every test below reproduces an actual bug from this repo's history.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from tests._diagnostics import (
    call_try_kwargs,
    call_with_hint,
    describe,
    describe_callable,
    require_attr,
    require_fields,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent

_REPO_ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# The ported Qlib behaviour: optional kwargs degrade, required ones do not
# ---------------------------------------------------------------------------


def test_try_kwargs_degrades_when_an_optional_argument_is_unexpected() -> None:
    """Qlib's `try_kwargs` contract: drop the optional kwargs and retry.

    Mirrors `init_instance_by_config`: `try` the decorated call, `except TypeError` retry
    without the decoration.
    """

    def fn(x: int) -> int:
        return x * 2

    # `population_size` is not a parameter -- the retry without it must succeed.
    assert call_try_kwargs(fn, args=(21,), population_size=50) == 42


def test_try_kwargs_passes_the_optional_argument_when_it_fits() -> None:
    """When the optional argument IS accepted, it must be used, not silently dropped."""

    def fn(x: int, *, scale: int = 1) -> int:
        return x * scale

    assert call_try_kwargs(fn, args=(10,), scale=3) == 30


def test_try_kwargs_reraises_with_the_signature_when_the_retry_also_fails() -> None:
    """A genuinely wrong REQUIRED argument must not be swallowed by the degrade.

    This is the line between Qlib's principled fallback and a silent default: dropping
    optional arguments is fine, hiding a missing required one is not.
    """

    def fn(required_a: int, required_b: int) -> int:
        return required_a + required_b

    with pytest.raises(TypeError) as exc:
        call_try_kwargs(fn, args=(1,), population_size=5)
    message = str(exc.value)
    assert "actual signature" in message
    assert "required_b" in message


def test_call_with_hint_names_the_real_signature() -> None:
    """`run_genetic_optimization(n_features=..., objective=...)` — the real signature is
    `(cache, forecast_result, population_size=...)`. A bare TypeError cost several cycles."""

    def real_fn(
        cache: object, forecast_result: object = None, *, population_size: int = 50
    ) -> None:
        return None

    with pytest.raises(TypeError) as exc:
        call_with_hint(real_fn, n_features=6, objective=lambda w: 0.0)
    message = str(exc.value)
    assert "actual signature" in message
    assert "population_size" in message


# ---------------------------------------------------------------------------
# Strict accessors: the `start_index` vs `start_idx` bug, made unmissable
# ---------------------------------------------------------------------------


@dataclasses.dataclass
class _Analog:
    """Mirrors the real HistoricalAnalog, whose field is `start_idx`."""

    start_idx: int
    dtw_distance: float


def test_require_attr_names_the_real_fields_instead_of_defaulting() -> None:
    """`getattr(analog, "start_index", -999)` returned -999 for every analog, so a test
    failed with "planted duplicate not among [-999, -999, ...]" — a manufactured defect."""
    with pytest.raises(AttributeError) as exc:
        require_attr(_Analog(5, 0.1), "start_index")
    message = str(exc.value)
    assert "start_idx" in message, f"the real field was not named: {message}"
    assert "Real fields" in message


def test_require_attr_returns_the_value_when_correct() -> None:
    assert require_attr(_Analog(5, 0.1), "start_idx") == 5


def test_require_attr_suggests_a_near_miss() -> None:
    class _Thing:
        def __init__(self) -> None:
            self.start_idx = 7

    with pytest.raises(AttributeError) as exc:
        require_attr(_Thing(), "start_index")
    assert "start_idx" in str(exc.value)


def test_require_fields_lists_what_is_missing() -> None:
    with pytest.raises(AttributeError) as exc:
        require_fields(_Analog(1, 0.2), "start_idx", "nope")
    assert "nope" in str(exc.value)
    assert "start_idx" in str(exc.value)


# ---------------------------------------------------------------------------
# describe(): "what am I actually looking at?"
# ---------------------------------------------------------------------------


def test_describe_identifies_the_nested_dict_matrix() -> None:
    """`copula_correlation` is `{'a': {'a': 1.0, 'b': 0.945}, ...}` — a matrix, not a
    scalar. `float()` on it raised "float() argument must be ... not 'dict'"."""
    matrix = {"a": {"a": 1.0, "b": 0.945}, "b": {"a": 0.945, "b": 1.0}}
    text = describe(matrix, name="copula_correlation")
    assert "dict" in text
    assert "first value type = dict" in text, text


def test_describe_identifies_dataclass_fields() -> None:
    text = describe(_Analog(1, 0.5), name="analog")
    assert "start_idx" in text
    assert "dtw_distance" in text


def test_describe_distinguishes_a_sequence_from_a_single_object() -> None:
    """`next_day` is a single OHLCCandle; `bar.open` over a list was the bug."""
    single = describe(_Analog(1, 0.5), name="next_day")
    many = describe([_Analog(1, 0.5), _Analog(2, 0.6)], name="bars")
    assert "sequence len" not in single
    assert "sequence len=2" in many
    assert "start_idx" in many


def test_describe_callable_names_module_and_parameters() -> None:
    text = describe_callable(require_attr)
    assert "require_attr" in text
    assert "obj" in text and "name" in text


# ---------------------------------------------------------------------------
# The CI split must actually cover the suite (Qlib's structural guarantee)
# ---------------------------------------------------------------------------


def test_ci_runs_both_marker_passes_and_neither_is_non_blocking() -> None:
    """Ported intent of Qlib's two test workflows: `-m "not slow"` AND `-m "slow"`.

    Qlib splits its suite across `test_qlib_from_source.yml` and
    `test_qlib_from_source_slow.yml` so that an exclusion is always paired with a run.
    This asserts the same property on our workflow by parsing it, not by reading it:
    both passes present, and neither made non-blocking (a `continue-on-error` or `|| true`
    would reintroduce the hole the split removes).
    """
    import yaml

    workflow = yaml.safe_load(
        (_REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    )
    steps = [s for job in workflow["jobs"].values() for s in job["steps"]]
    runs = [str(s.get("run", "")) for s in steps if "pytest" in str(s.get("run", ""))]

    assert any('-m "not slow"' in r for r in runs), "the fast pass is missing"
    assert any('-m "slow"' in r and "not slow" not in r for r in runs), "the slow pass is missing"
    for step in steps:
        if "pytest" in str(step.get("run", "")):
            assert not step.get("continue-on-error"), (
                f"a test pass is non-blocking: {step.get('name')!r}"
            )
            assert "|| true" not in str(step.get("run", "")), (
                f"a test pass swallows failure: {step.get('name')!r}"
            )
