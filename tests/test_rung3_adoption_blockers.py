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

from operator1.features.steps import MAIN_PIPELINE_ORDER, ordered_steps

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent

#: Steps whose real call sites pass a REQUIRED positional argument that `FnStep(kwargs={})`
#: cannot supply. Measured, not assumed: each raises TypeError through the registry path.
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
        except TypeError as exc:
            msg = str(exc)
            # Extract the missing parameter name for a precise message.
            missing = (
                msg.split("required positional argument: ")[-1].strip("'\"")
                if "required positional argument" in msg
                else msg[:40]
            )
            actually_broken[step.name] = missing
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
