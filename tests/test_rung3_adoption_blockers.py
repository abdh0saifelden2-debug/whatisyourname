"""`ordered_steps` cannot yet drive the pipeline, and that must be mechanical (Rung 3).

Research + measurement: `plans/rung3-adoption-measured-plan.md`. The round-3 plan scoped rung 3 as
"adopt `ordered_steps` at 35 call sites". Running every registered step through the registry path
showed what that would do:

    run through the registry: 14 OK, 3 TypeError, 0 other-error
    compute_options_signals    missing 1 required positional argument: 'ticker'
    compute_six_proxies        missing 1 required positional argument: 'profile'
    compute_product_metrics    missing 1 required positional argument: 'segment_result'

And the 11 that "succeeded" did so with **silently absent inputs**:

    compute_news_sentiment  -> "No symbol for sentiment -- skipping news fetch"
    compute_peer_ranking    -> "No linked entity caches available for peer ranking"

So the adoption is blocked on **argument plumbing**, not on order. That distinction is the
deliverable: this file makes the 3/11 split a test, so a future "unify the call sites" attempt
fails here instead of producing three crashes and eleven computations that quietly ran without
their data.

The order side is ALREADY solved and tested in `tests/test_entry_point_parity.py` — one declared
inversion with a measured reason, four passing tests.
"""

from __future__ import annotations

import inspect
import pathlib

import numpy as np
import pandas as pd
import pytest

from operator1.features.steps import MAIN_PIPELINE_ORDER, ordered_steps

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

#: Steps that need a second argument the registry cannot invent. Measured, not assumed: each
#: raises TypeError through the registry path when run without it.
#:
#: As of the `required_args` change, these steps DECLARE the parameter, so `FnStep.apply`
#: refuses with a named reason instead of failing with a bare TypeError -- and
#: `run_steps(provide=...)` can supply it per run.
#:
#: This list is the blocker for rung-3 adoption. Shrinking it (by giving the registry a
#: `required_args` declaration and threading values through `run_steps(provide=...)`) is what
#: makes adoption possible; deleting entries without doing that work would make this test lie.
_REGISTRY_CANNOT_SUPPLY: dict[str, str] = {
    "compute_options_signals": "ticker",
    "compute_six_proxies": "profile",
    # `segment_data`, not `segment_result`: I took the name from the CALL SITE's variable
    # (`_seg_result`) instead of the signature. The signature is authoritative, and the test's
    # own signature check caught the difference.
    "compute_product_metrics": "segment_data",
}


def _minimal_cache() -> pd.DataFrame:
    """Just enough columns for the registry steps to reach their argument checks."""
    n = 80
    return pd.DataFrame(
        {
            "close": np.linspace(100, 110, n),
            "return_1d": np.zeros(n),
            "volatility_21d": np.zeros(n),
            "volume": np.ones(n),
        },
        index=pd.date_range("2020-01-01", periods=n, freq="D"),
    )


def test_registry_cannot_supply_exactly_the_measured_steps() -> None:
    """The 3/11 split, asserted. A future adoption attempt fails HERE, not in a real run.

    Falsified when a step that raises TypeError through the registry is missing from the map
    (something new broke), or when a mapped step no longer raises (the blocker shrank and the map
    should shrink with it).
    """
    cache = _minimal_cache()
    actually_broken: dict[str, str] = {}
    for step in ordered_steps():
        try:
            step.apply(cache)
        except TypeError:
            # Read the parameter from the step's own DECLARATION, not by parsing the error
            # message. The message changed when `required_args` was added (it now names the
            # requirement), and a parser tied to the old wording reported the whole sentence
            # as the parameter name. The declaration is the stable source.
            declared = list(getattr(step, "required_args", ()) or ())
            actually_broken[step.name] = declared[0] if declared else "<undeclared>"
        except Exception:  # data-shape failures are not this test's concern
            continue

    assert actually_broken == _REGISTRY_CANNOT_SUPPLY, (
        "the set of steps the registry cannot drive has changed.\n"
        f"  measured now : {actually_broken}\n"
        f"  recorded     : {_REGISTRY_CANNOT_SUPPLY}\n"
        "If this SHRANK, rung-3 adoption became more viable -- update the map and the plan. "
        "If it GREW, a step gained a required argument and the registry's kwargs={} claim is "
        "now false for it."
    )


def test_the_mapped_steps_genuinely_require_an_argument() -> None:
    """Each mapped step must actually have a required parameter -- not merely be unlucky.

    Checking the signature rather than trusting the TypeError message keeps the map honest: a
    step that fails for a different reason must not be filed here.
    """
    steps = {s.name: s for s in ordered_steps()}
    for name, argname in _REGISTRY_CANNOT_SUPPLY.items():
        assert name in steps, f"{name} is mapped but not registered"
        fn = steps[name].fn
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        required = [
            p.name
            for p in params
            if p.name != "cache"
            and p.default is inspect.Parameter.empty
            and p.kind
            in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        assert required, f"{name} has no required argument, so the map entry is wrong"
        assert argname in required, f"{name} requires {required} but the map says {argname!r}"


def test_no_production_path_drives_the_registry() -> None:
    """`ordered_steps` is a seam with no production caller -- the state the plan describes.

    Pinned so that whoever does adopt it must first make this test fail deliberately, rather than
    discovering the 3/11 split at runtime. The injection is documented in the plan: adoption needs
    `required_args` + `run_steps(provide=...)` first.
    """
    for entry in ("main.py", "backtest_runner.py"):
        src = (_REPO_ROOT / entry).read_text(encoding="utf-8")
        assert "ordered_steps" not in src, (
            f"{entry} now calls ordered_steps. That is the rung-3 adoption: before enabling it, "
            "give the registry a `required_args` declaration and thread values through "
            "run_steps(provide=...), or the three mapped steps raise TypeError and eleven more "
            "run with silently absent inputs. Update this test as part of that change."
        )


def test_pipeline_order_is_complete_and_unique() -> None:
    """The declared order names every registered step exactly once."""
    assert len(MAIN_PIPELINE_ORDER) == len(set(MAIN_PIPELINE_ORDER))
    registered = {s.name for s in ordered_steps()}
    assert set(MAIN_PIPELINE_ORDER) == registered, (
        f"declared order and registry disagree: "
        f"only-declared={sorted(set(MAIN_PIPELINE_ORDER) - registered)}, "
        f"only-registered={sorted(registered - set(MAIN_PIPELINE_ORDER))}"
    )


def test_order_is_explicit_and_not_sorted_by_the_runner() -> None:
    """`run_steps` documents that it does NOT sort: order is a caller responsibility.

    Recorded from the donor's own rationale (`processor.py:199` docstring: "The caller supplies
    the order; this function does not sort, because a wrong order is a bug, not a preference").
    """
    from operator1.features.processor import run_steps

    doc = (run_steps.__doc__ or "").lower()
    assert "does not sort" in doc, (
        "run_steps no longer states that it is order-explicit; the ordering contract may have "
        "changed and MAIN_PIPELINE_ORDER would no longer be the sole declaration"
    )


# ---------------------------------------------------------------------------
# The `required_args` contract (what makes adoption possible later)
# ---------------------------------------------------------------------------


def test_required_args_is_declared_for_every_input_needing_step() -> None:
    """A step that cannot run on the frame alone must SAY so.

    Before this change the registry asserted `kwargs={}` for all 17 steps, so `apply()`
    could not distinguish "runnable" from "about to raise". Measured consequence: 3 steps
    raised TypeError and 11 ran with silently absent inputs.
    """
    steps = {s.name: s for s in ordered_steps()}
    for name, param in _REGISTRY_CANNOT_SUPPLY.items():
        assert name in steps, f"{name} is not registered"
        assert param in steps[name].required_args, (
            f"{name} requires {param!r} but does not declare it; the registry would again "
            f"claim it is cache-only"
        )


def test_apply_refuses_with_a_named_reason_not_a_bare_typeerror() -> None:
    """The failure must name the missing parameter and say how to supply it.

    Falsified if the error is the wrapped function's own bare TypeError -- that is the state
    this change exists to replace, because it cannot distinguish a missing input from any
    other argument problem.
    """
    steps = {s.name: s for s in ordered_steps()}
    for name, param in _REGISTRY_CANNOT_SUPPLY.items():
        with pytest.raises(TypeError) as exc:
            steps[name].apply(_minimal_cache())
        msg = str(exc.value)
        assert "requires" in msg and param in msg, f"{name}: unhelpful error {msg!r}"
        assert "provide" in msg or "kwargs" in msg, (
            f"{name}: the error does not say how to supply the value: {msg!r}"
        )


def test_supplying_the_requirement_makes_the_step_runnable() -> None:
    """`build_steps(**{name: value})` binds positionally and clears the requirement."""
    from operator1.features.steps import build_steps

    supplied = {
        "compute_options_signals": "AAPL",
        "compute_product_metrics": {"segments": []},
        "compute_six_proxies": {"name": "X", "sector": "Tech"},
    }
    steps = build_steps(**supplied)
    for name in supplied:
        assert steps[name].missing_required() == [], (
            f"{name} still reports a missing requirement after being supplied"
        )


def test_run_steps_provide_binds_per_run_without_leaking() -> None:
    """`provide=` mirrors Qlib's `cls_kwargs`, and must not mutate the registry.

    A leak would mean a second run inherits the first run's inputs -- the kind of shared
    mutable state the FnStep extraction was designed to avoid.
    """
    from operator1.features.processor import run_steps
    from operator1.features.steps import build_steps

    steps = build_steps()
    one = [steps["compute_six_proxies"]]

    with pytest.raises(TypeError):
        run_steps(_minimal_cache(), one)

    frame, _results = run_steps(
        _minimal_cache(), one, provide={"compute_six_proxies": {"profile": {"name": "X"}}}
    )
    assert isinstance(frame, pd.DataFrame)
    # The registry entry must be unchanged: still requires profile.
    assert steps["compute_six_proxies"].missing_required() == ["profile"], (
        "provide= leaked into the registry entry"
    )


def test_self_contained_steps_declare_nothing() -> None:
    """Steps that genuinely need only the frame must not over-declare.

    Over-declaring would make adoption impossible for no reason -- the inverse error.
    """
    for step in ordered_steps():
        if step.name in _REGISTRY_CANNOT_SUPPLY:
            continue
        assert step.required_args == (), (
            f"{step.name} declares {step.required_args} but is measured as frame-only"
        )


# ---------------------------------------------------------------------------
# The OTHER half of the 3/11 split: silent degradation, not TypeError
# ---------------------------------------------------------------------------


def test_steps_that_degrade_silently_declare_what_they_need() -> None:
    """`required_args` catches the 3 that raise. It cannot catch the ones that DON'T.

    Measured: 12 steps have defaulted parameters, so they run, return a frame, and quietly
    skip work. Two observed examples from a real pipeline run:

        compute_news_sentiment -> "No symbol for sentiment -- skipping news fetch"
        compute_peer_ranking   -> "No linked entity caches available for peer ranking"

    A green run could not distinguish those from "computed". `degrades_without` makes the
    absence reportable.
    """
    declaring = {s.name: s for s in ordered_steps() if s.degrades_without}
    assert declaring, "no step declares degrades_without; the silent half is undeclared again"

    # The two measured examples must be declared.
    assert "compute_news_sentiment" in declaring
    assert "compute_peer_ranking" in declaring
    assert "llm_client" in declaring["compute_news_sentiment"].degrades_without
    assert "linked_caches" in declaring["compute_peer_ranking"].degrades_without


def test_degrades_without_names_a_real_optional_parameter() -> None:
    """A declaration naming a nonexistent or required parameter is misinformation.

    Checked against the real signature, so the table cannot drift from the code.
    """
    import inspect

    for step in ordered_steps():
        if not step.degrades_without:
            continue
        params = inspect.signature(step.fn).parameters
        for name in step.degrades_without:
            assert name in params, (
                f"{step.name}.degrades_without names {name!r}, which is not a parameter"
            )
            assert params[name].default is not inspect.Parameter.empty, (
                f"{step.name}.degrades_without names {name!r}, but it is a REQUIRED parameter "
                "-- that belongs in required_args, where it raises"
            )


def test_degraded_fields_reports_what_is_missing_and_clears_when_supplied() -> None:
    """The report must be accurate in both directions."""
    from operator1.features.steps import build_steps

    steps = build_steps()
    news = steps["compute_news_sentiment"]
    assert news.degraded_fields(), "an unsupplied step reports nothing missing"

    supplied = build_steps()
    from dataclasses import replace

    filled = replace(news, kwargs={"llm_client": object(), "symbol": "AAPL", "market_id": "us"})
    assert filled.degraded_fields() == [], f"supplied step still reports {filled.degraded_fields()}"
    assert supplied is not None


def test_a_step_with_no_optional_inputs_declares_no_degradation() -> None:
    """Over-declaring would make every run look degraded, and the signal worthless."""
    for step in ordered_steps():
        if step.name in _REGISTRY_CANNOT_SUPPLY:
            continue
        if step.degrades_without:
            continue
        assert step.degraded_fields() == []


# ---------------------------------------------------------------------------
# The byte-identical gate that step 4 depends on
# ---------------------------------------------------------------------------


def test_run_steps_is_byte_identical_to_manual_sequencing() -> None:
    """The gate for adopting `run_steps` at the real call sites (rung 3 step 4).

    Drives all 17 steps twice -- once by hand in a loop the way `main.py` does it today, once
    through `run_steps(provide=...)` -- and requires the resulting frames to be EXACTLY equal
    (`DataFrame.equals`, not a tolerance). Without this, switching the call sites would be an
    unverified change to the pipeline's output; with it, the switch is provably inert for the
    supplied inputs.

    This is what makes step 4 possible. It does not perform step 4.
    """
    from dataclasses import replace

    from operator1.features.processor import run_steps
    from operator1.features.steps import build_steps

    n = 90
    rng = np.random.default_rng(3)
    cache = pd.DataFrame(
        {
            "close": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))),
            "return_1d": rng.normal(0, 0.01, n),
            "volatility_21d": pd.Series(rng.normal(0, 0.01, n)).rolling(21).std().bfill().values,
            "volume": rng.integers(1_000_000, 5_000_000, n).astype(float),
        },
        index=pd.date_range("2022-01-01", periods=n, freq="D"),
    )
    provide = {
        "compute_options_signals": {"ticker": "AAPL"},
        "compute_six_proxies": {"profile": {"name": "A", "sector": "Tech"}},
        "compute_product_metrics": {"segment_data": {}},
        "compute_peer_ranking": {"linked_caches": {}},
    }
    steps = build_steps()
    order = [s.name for s in ordered_steps()]

    manual = cache
    for name in order:
        step = replace(steps[name], kwargs={**steps[name].kwargs, **provide.get(name, {})})
        manual = step.apply(manual)

    driven, _results = run_steps(cache, [steps[nm] for nm in order], provide=provide)

    assert manual.shape == driven.shape, f"shape differs: {manual.shape} vs {driven.shape}"
    assert manual.equals(driven), (
        "run_steps produced a different frame from manual sequencing -- the adoption is NOT "
        "safe and step 4 must not proceed"
    )
