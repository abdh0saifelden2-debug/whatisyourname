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

import ast
import inspect
import pathlib
from datetime import date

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
        # INTENTIONAL:  a data-shape failure while reading a step declaration is not this test
        # it asserts on the declared/emitted CONTRACT, not on every step data.
        except TypeError:
            # Read the parameter from the step's own DECLARATION, not by parsing the error
            # message. The message changed when `required_args` was added (it now names the
            # requirement), and a parser tied to the old wording reported the whole sentence
            # as the parameter name. The declaration is the stable source.
            declared = list(getattr(step, "required_args", ()) or ())
            actually_broken[step.name] = declared[0] if declared else "<undeclared>"
        except Exception:  # INTENTIONAL: data-shape failures are not this test's concern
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


def _injected_data() -> dict[str, dict[str, object]]:
    """Fixed, network-free substitutes for the four steps that fetch.

    The gate failed on ``cross_asset_stress`` because ``compute_cross_asset_signals`` calls
    ``yfinance.download`` *inside* the step, so two runs on the same frame got different
    market data -- measured as flaky, ``[True, False, False, False]`` over four trials. The
    same applies to the other three fetchers. These fixtures are the injection: with them the
    steps are pure transforms, which is what a Qlib ``Processor`` always is.
    """
    from operator1.features.options_signals import OptionsInputs

    # 260 business days x 16 tickers, enough for the 252d rank and the 21d windows.
    idx = pd.date_range("2022-01-03", periods=260, freq="B")
    rng = np.random.default_rng(7)
    tickers = [
        "SPY",
        "XLK",
        "XLE",
        "XLF",
        "XLV",
        "XLI",
        "XLP",
        "XLY",
        "XLU",
        "XLB",
        "XLRE",
        "XLC",
        "^TNX",
        "^IRX",
        "GC=F",
        "DX-Y.NYB",
    ]
    etf_close = pd.DataFrame(
        {t: 100 * np.exp(np.cumsum(rng.normal(0, 0.008, 260))) for t in tickers}, index=idx
    )

    # A chain with volume over the 100 minimum and a delta column, so PCR and risk reversal
    # both produce numbers rather than None -- a fixture that silently yields None would make
    # the gate pass while exercising nothing.
    chain = pd.DataFrame(
        {
            "strike": [95.0, 100.0, 105.0],
            "impliedVolatility": [0.32, 0.30, 0.28],
            "lastPrice": [2.5, 2.0, 1.5],
            "volume": [150, 200, 160],
            "openInterest": [500, 600, 450],
            "delta": [0.65, 0.50, 0.35],
        }
    )
    return {
        "compute_cross_asset_signals": {"close_df": etf_close},
        "compute_options_signals": {
            "options_data": OptionsInputs(
                nearest_expiry="2023-01-20",
                calls=chain,
                puts=chain.copy(),
                time_to_expiry=0.05,
                vix_term_structure=1.05,
                skew_index=130.0,
            )
        },
        # A real date, not the sentinel: the sentinel means "looked, found nothing", which
        # would exercise less than a fetched date does. `reference_date` is supplied TOO,
        # because `earnings_date_override` alone removes the network call but leaves
        # `ref_date = date.today()` -- so the step's `days_to_next_event` would change daily
        # and this gate's output would not be reproducible across days.
        "compute_event_calendar_features": {
            "earnings_date_override": date(2023, 1, 26),
            "reference_date": date(2023, 1, 10),
        },
        # An empty list is a *supplied* source: no fetch, and the SIX path still runs.
        "compute_six_proxies": {"insider_source": []},
        # Articles dated INSIDE the gate's window, so the "outside the cache window" path --
        # which drops every article and injects nothing -- is not what is being measured.
        "compute_news_sentiment": {
            "news_df": pd.DataFrame(
                {
                    "title": ["Quarterly results beat expectations", "Analyst upgrade"],
                    "date": ["2022-02-01", "2022-02-10"],
                    "source": ["wire", "wire"],
                    "url": ["https://example.invalid/a", "https://example.invalid/b"],
                }
            )
        },
    }


def test_injected_gate_data_is_complete() -> None:
    """Every step that fetches must be covered by the gate's fixtures.

    Without this the gate can pass while a step still reaches the network -- the fixture set
    and the declaration could drift apart and nothing would say so. Falsified by adding an
    ``io_args`` declaration without teaching ``_injected_data`` about it.
    """
    injected = _injected_data()
    declaring = {s.name: s for s in ordered_steps() if s.io_args}
    assert declaring, "no step declares io_args; the declaration has been removed"
    for name, step in declaring.items():
        assert name in injected, (
            f"{name} declares io_args={step.io_args} but the gate's fixtures do not supply "
            "it, so the gate would still fetch for that step"
        )
        supplied = injected[name]
        missing = [a for a in step.io_args if a not in supplied]
        assert not missing, f"{name}: fixtures do not cover {missing}"


def test_run_steps_is_byte_identical_to_manual_sequencing() -> None:
    """The gate for adopting `run_steps` at the real call sites (rung 3 step 4).

    Drives all 17 steps twice -- once by hand in a loop the way `main.py` does it today, once
    through `run_steps(provide=...)` -- and requires the resulting frames to be EXACTLY equal
    (`DataFrame.equals`, not a tolerance). Without this, switching the call sites would be an
    unverified change to the pipeline's output; with it, the switch is provably inert for the
    supplied inputs.

    This is what makes step 4 possible. It does not perform step 4.

    Every step that would fetch is supplied from `_injected_data`, because the first version
    of this gate was **flaky** rather than wrong: it reached the network, so it passed only
    when two consecutive fetches returned identical data (`[True, False, False, False]` over
    four trials; the deciding column was `cross_asset_stress`). A gate that passes by luck is
    a hole, so the run is now offline by construction and exercised three times.
    """
    from dataclasses import replace

    from operator1.features.processor import run_steps
    from operator1.features.steps import build_steps

    n = 90

    def fresh() -> pd.DataFrame:
        # Called per run: a shared frame would let the first run mutate the second's input.
        rng = np.random.default_rng(3)
        return pd.DataFrame(
            {
                "close": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))),
                "return_1d": rng.normal(0, 0.01, n),
                "volatility_21d": pd.Series(rng.normal(0, 0.01, n))
                .rolling(21)
                .std()
                .bfill()
                .values,
                "volume": rng.integers(1_000_000, 5_000_000, n).astype(float),
            },
            index=pd.date_range("2022-01-01", periods=n, freq="D"),
        )

    provide = _with_injections(
        {
            "compute_options_signals": {"ticker": "AAPL"},
            "compute_six_proxies": {"profile": {"name": "A", "sector": "Tech"}},
            "compute_product_metrics": {"segment_data": {}},
            "compute_peer_ranking": {"linked_caches": {}},
            "compute_cross_asset_signals": {"sector": "Tech"},
        }
    )
    steps = build_steps()
    order = [s.name for s in ordered_steps()]

    for trial in range(3):
        manual = fresh()
        for name in order:
            step = replace(steps[name], kwargs={**steps[name].kwargs, **provide.get(name, {})})
            manual = step.apply(manual)

        driven, _results = run_steps(fresh(), [steps[nm] for nm in order], provide=provide)

        assert manual.shape == driven.shape, f"shape differs: {manual.shape} vs {driven.shape}"
        differing = [c for c in manual.columns if not manual[c].equals(driven[c])]
        assert manual.equals(driven), (
            f"trial {trial}: run_steps produced a different frame from manual sequencing "
            f"(columns: {differing[:5]}) -- the adoption is NOT safe and step 4 must not proceed"
        )


def test_the_gate_would_still_fetch_without_the_injection() -> None:
    """The gate's own false-positive control.

    The gate is only meaningful if the injection is what removes the fetch. This drives the
    two heaviest fetchers *without* their ``io_args`` and **counts** the fetch attempts,
    requiring at least one. If zero attempts were made, the injection would be a no-op and the
    "byte-identical" claim would be measuring nothing.

    Counting rather than expecting an exception, because ``_fetch_etf_data`` deliberately
    swallows fetch errors and returns an empty frame -- an exception-based control would pass
    whether or not the fetch happened. `yfinance` is stubbed, so this needs no connectivity.
    """
    from operator1.features.cross_asset_signals import compute_cross_asset_signals
    from operator1.features.options_signals import compute_options_signals

    attempts: list[str] = []

    with _counting_yfinance(attempts):
        # No `close_df` / `options_data`: these must fetch.
        compute_cross_asset_signals(_minimal_cache(), sector="Tech")
        compute_options_signals(_minimal_cache(), ticker="AAPL")

    assert attempts, (
        "neither step attempted a fetch without its io_arg, so the injection seam is not what "
        "removes the network call and the byte-identical gate proves nothing"
    )
    # And with the seams supplied, the same two steps must NOT touch yfinance at all.
    supplied: list[str] = []
    injected = _injected_data()
    with _counting_yfinance(supplied):
        compute_cross_asset_signals(
            _minimal_cache(),
            sector="Tech",
            close_df=injected["compute_cross_asset_signals"]["close_df"],
        )
        compute_options_signals(
            _minimal_cache(),
            ticker="AAPL",
            options_data=injected["compute_options_signals"]["options_data"],
        )
    assert not supplied, f"the injection did not prevent the fetch: {supplied}"


class _counting_yfinance:
    """Context manager: record every ``yf.download`` / ``yf.Ticker`` call, stub them out.

    ``Ticker`` is replaced with a stub whose ``options`` is empty, so the options step returns
    early ("no options expirations available") instead of touching the network for a chain.
    """

    def __init__(self, sink: list[str]) -> None:
        self._sink = sink
        self._download: object = None
        self._original_ticker: object = None

    def __enter__(self) -> None:
        import yfinance as yf

        self._download = yf.download
        self._original_ticker = yf.Ticker

        def _download(*args: object, **kwargs: object) -> object:
            self._sink.append("download")
            return pd.DataFrame()

        class _Ticker:
            def __init__(self, *args: object, **kwargs: object) -> None:
                self._sink.append("Ticker")

            @property
            def options(self) -> list[str]:
                return []

            def option_chain(self, *args: object, **kwargs: object) -> object:
                raise AssertionError("option_chain called despite no expirations")

        yf.download = _download  # type: ignore[assignment]
        yf.Ticker = _Ticker  # type: ignore[assignment]

    def __exit__(self, *exc: object) -> None:
        import yfinance as yf

        yf.download = self._download  # type: ignore[assignment]
        yf.Ticker = self._original_ticker  # type: ignore[assignment]


def _with_injections(provide: dict[str, dict[str, object]]) -> dict[str, dict[str, object]]:
    """Return *provide* plus every step's ``io_args`` from :func:`_injected_data`.

    Merged PER STEP -- a plain ``dict.update`` would replace a whole inner dict, dropping the
    step's other supplied arguments (which is how the gate's first version lost
    ``compute_options_signals``'s ``ticker``).

    Used by every test that drives the pipeline, so no test in this file reaches the network.
    A test that quietly fetches is a test whose result depends on the weather of the market
    data, and one that takes 90 s doing it.
    """
    merged = {name: dict(values) for name, values in provide.items()}
    for step_name, values in _injected_data().items():
        merged[step_name] = {**merged.get(step_name, {}), **values}
    return merged


def test_run_steps_reports_degraded_steps() -> None:
    """The declaration must have a CONSUMER, not just a definition.

    `degraded_fields()` was initially callable and called by nothing -- the "declared but
    unread" defect (F09/F11/F24) this engagement kept finding. `run_steps` now records it under
    `results["degraded_steps"]`, so a caller can tell a full run from a partial one.

    Verified in both directions, because a reporter that always fires is as useless as one that
    never does.
    """
    from operator1.features.processor import run_steps
    from operator1.features.steps import build_steps

    n = 70
    rng = np.random.default_rng(1)
    cache = pd.DataFrame(
        {
            "close": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))),
            "return_1d": rng.normal(0, 0.01, n),
            "volatility_21d": pd.Series(rng.normal(0, 0.01, n)).rolling(21).std().bfill().values,
            "volume": rng.integers(1_000_000, 5_000_000, n).astype(float),
        },
        index=pd.date_range("2022-01-01", periods=n, freq="D"),
    )
    steps = build_steps()
    order = [s.name for s in ordered_steps()]

    required_only = _with_injections(
        {
            "compute_options_signals": {"ticker": "A"},
            "compute_six_proxies": {"profile": {"name": "A", "sector": "T"}},
            "compute_product_metrics": {"segment_data": {}},
        }
    )
    _frame, results = run_steps(cache, [steps[nm] for nm in order], provide=required_only)
    degraded = results.get("degraded_steps", {})
    assert degraded, "a partially-supplied run reported no degradation"
    assert "compute_news_sentiment" in degraded
    assert "llm_client" in degraded["compute_news_sentiment"]

    full = _with_injections(
        {
            **required_only,
            "compute_cross_asset_signals": {"sector": "Tech"},
            "compute_macro_quadrant": {"macro_data": {}},
            "compute_market_buying_power": {"macro_data": {}},
            "compute_event_calendar_features": {"ticker": "A", "filing_calendar_result": {}},
            "compute_peer_ranking": {"linked_caches": {}},
            "compute_news_sentiment": {
                "llm_client": object(),
                "symbol": "A",
                "market_id": "us",
            },
            "compute_geographic_metrics": {"geo_segments": {}, "subsidiaries": {}},
        }
    )
    _frame2, results_full = run_steps(cache, [steps[nm] for nm in order], provide=full)
    assert "degraded_steps" not in results_full, (
        f"a fully-supplied run still reports degradation: {results_full.get('degraded_steps')}"
    )


def test_io_args_name_real_optional_parameters() -> None:
    """A step's ``io_args`` must name parameters that exist and are optional.

    A *parameter* belongs to one category: a required one raises, so it belongs in
    ``required_args``; a defaulted one that also gates I/O is the only overlap that is real
    (``compute_event_calendar_features``'s ``ticker`` both skips work and avoids a fetch, so it
    is legitimately in ``degrades_without``). What is never valid is the *same name* in both
    ``io_args`` and ``required_args``: that would mean a step cannot run without a value and
    also fetches when it lacks it. Checked against the real signature, so the tables cannot
    drift from the code.
    """
    for step in ordered_steps():
        if not step.io_args:
            continue
        params = inspect.signature(step.fn).parameters
        for name in step.io_args:
            assert name in params, f"{step.name}.io_args names {name!r}, not a parameter"
            assert params[name].default is not inspect.Parameter.empty, (
                f"{step.name}.io_args names {name!r}, but it is REQUIRED -- that belongs in "
                "required_args, where it raises instead of fetching"
            )
            assert name not in step.required_args, (
                f"{step.name} declares {name!r} as both required and io"
            )
            assert name not in step.degrades_without, (
                f"{step.name} declares {name!r} as both degrading and io; they are different "
                "claims -- one skips work, the other performs I/O"
            )


def test_missing_io_reports_the_fetch_and_clears_when_supplied() -> None:
    """``missing_io`` must be accurate in both directions -- the declaration needs a reader.

    A declaration nothing reads is the F09/F11/F24 defect this engagement kept finding, so
    the I/O property is checked the same way the degradation property is: reported when not
    supplied, empty when supplied.

    Supplied through ``kwargs=`` rather than ``build_steps(**...)``: that route binds
    *positionally*, which is right for ``required_args`` (a step's second parameter) but wrong
    for an injection seam sitting fourth in the signature. The gate supplies its injections
    through ``provide=``/``kwargs=`` for the same reason.
    """
    from dataclasses import replace

    from operator1.features.steps import build_steps

    registry = build_steps()
    for step in ordered_steps():
        if not step.io_args:
            continue
        assert step.missing_io() == list(step.io_args), (
            f"{step.name} would fetch but reports missing_io()={step.missing_io()}"
        )
        supplied = {name: object() for name in step.io_args}
        filled = replace(registry[step.name], kwargs={**registry[step.name].kwargs, **supplied})
        assert filled.missing_io() == [], (
            f"{step.name} still reports {filled.missing_io()} after being supplied"
        )
        # The registry entry itself must be untouched: this is the leak check, and it is why
        # `replace` is used instead of mutating `kwargs` in place.
        assert registry[step.name].missing_io() == list(step.io_args), (
            f"{step.name}: supplying io_args mutated the registry entry"
        )


def test_only_measured_steps_declare_io() -> None:
    """Over-declaring would make every step look like a fetcher and the signal worthless.

    Five steps were measured to fetch (see ``_IO_ARGS``). The list is pinned because it took
    three measurements to get right, each one finding a step the previous instrumentation had
    missed:

    * pass 1 (``yfinance`` + ``requests``) found 2 -- missed `event_calendar` (needs a truthy
      ``ticker``) and `six_proxies` (needs ``market_id == "ch_six"`` **and** an ``isin``);
    * pass 2 (realistic profile + ``yf.Ticker``) found 4 -- missed `news_sentiment`, whose
      fetch goes through ``feedparser``'s own HTTP, invisible to a yfinance-only stub;
    * pass 3 (a socket-level counter) found the 5th and proved it.
    """
    declaring = sorted(s.name for s in ordered_steps() if s.io_args)
    assert declaring == [
        "compute_cross_asset_signals",
        "compute_event_calendar_features",
        "compute_news_sentiment",
        "compute_options_signals",
        "compute_six_proxies",
    ], f"the set of io-declaring steps changed: {declaring}"


def test_the_whole_file_runs_no_pipeline_without_injection() -> None:
    """Socket-level proof that the injections remove the network, not a stub's blind spot.

    Counting at ``socket.socket.connect`` rather than patching each library is what makes this
    trustworthy: the first two measurement passes patched only ``yfinance``/``requests`` and
    therefore could not see `compute_news_sentiment`'s fetch, which goes through
    ``feedparser``'s own HTTP. A stub is a blind spot; a socket counter is not.

    Both directions:

    * WITH injections -> zero connection attempts;
    * WITHOUT the news injection but with `symbol` supplied -> at least one, which is the
      measurement that exposed the third undercount.
    """
    import socket

    from operator1.features.news_sentiment import compute_news_sentiment
    from operator1.features.processor import run_steps
    from operator1.features.steps import build_steps

    n = 70

    def fresh() -> pd.DataFrame:
        rng = np.random.default_rng(5)
        return pd.DataFrame(
            {
                "close": 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n))),
                "return_1d": rng.normal(0, 0.01, n),
                "volatility_21d": pd.Series(rng.normal(0, 0.01, n))
                .rolling(21)
                .std()
                .bfill()
                .values,
                "volume": rng.integers(1_000_000, 5_000_000, n).astype(float),
            },
            index=pd.date_range("2022-01-01", periods=n, freq="D"),
        )

    attempts: list[object] = []
    original_connect = socket.socket.connect

    def _counting_connect(self: object, address: object, *args: object, **kwargs: object) -> None:
        attempts.append(address)
        raise AssertionError(
            f"OUTBOUND CONNECTION to {address} -- the injection did not prevent it"
        )

    prov = _with_injections(
        {
            "compute_options_signals": {"ticker": "AAPL"},
            "compute_six_proxies": {"profile": {"name": "A", "sector": "Tech"}},
            "compute_product_metrics": {"segment_data": {}},
            "compute_peer_ranking": {"linked_caches": {}},
            "compute_cross_asset_signals": {"sector": "Tech"},
        }
    )
    steps = build_steps()
    order = [s.name for s in ordered_steps()]

    from operator1.features import news_sentiment as _news

    fetcher_calls: list[str] = []
    original_gnews = _news._fetch_news_gnews
    original_rss = _news._fetch_news_rss

    def _record(name: str) -> object:
        def _wrapper(*args: object, **kwargs: object) -> pd.DataFrame:
            fetcher_calls.append(name)
            return pd.DataFrame()

        return _wrapper

    socket.socket.connect = _counting_connect  # type: ignore[assignment]
    _news._fetch_news_gnews = _record("gnews")  # type: ignore[assignment]
    _news._fetch_news_rss = _record("rss")  # type: ignore[assignment]
    try:
        # Fully injected: must not attempt a single connection, nor even call a news fetcher.
        run_steps(fresh(), [steps[nm] for nm in order], provide=prov)
        run_steps(fresh(), [steps[nm] for nm in order], provide=prov)
        assert not attempts, f"the injected pipeline still connected to {attempts[:3]}"
        assert not fetcher_calls, f"the injected pipeline still called {fetcher_calls}"

        # Now DROP the news injection but keep `symbol`: this is the configuration that fetched
        # 13 live articles. `llm_client` does NOT gate the fetch, despite `degrades_without`
        # naming it -- so a run that looks "degraded" can still be doing I/O. The fetchers are
        # stubbed to record rather than connect, so the control needs no network -- what is
        # measured is whether the fetch is *attempted*, which is the property `news_df` removes.
        compute_news_sentiment(fresh(), symbol="AAPL", market_id="us", company_name="Apple Inc")
    finally:
        socket.socket.connect = original_connect  # type: ignore[assignment]
        _news._fetch_news_gnews = original_gnews  # type: ignore[assignment]
        _news._fetch_news_rss = original_rss  # type: ignore[assignment]

    assert fetcher_calls, (
        "no news fetcher was called even WITHOUT `news_df` and WITH `symbol`, so `news_df` is "
        "no longer what prevents that fetch and this control proves nothing"
    )


def test_io_declaration_matches_measured_network_behaviour() -> None:
    """The declaration must equal what the module actually does -- measured, not asserted.

    Cross-checks both directions: a step declaring ``io_args`` must belong to a module that
    imports a network client, and every step whose module imports one must declare either
    ``io_args`` (it fetches) or ``degrades_without`` (absence skips the work). Neither would
    mean its network use is undeclared. A static AST check, so it holds without reaching the
    network.
    """
    net_modules = {
        step.fn.__module__
        for step in ordered_steps()
        if _module_imports_network_client(pathlib.Path(inspect.getfile(step.fn)))
    }
    assert net_modules, "no module imports a network client; the scan itself has broken"

    declaring = {s.name for s in ordered_steps() if s.io_args}
    for step in ordered_steps():
        imports_net = step.fn.__module__ in net_modules
        if step.name in declaring:
            assert imports_net, (
                f"{step.name} declares io_args but its module imports no network client -- "
                "the declaration overstates"
            )
        elif imports_net:
            # Allowed only if the fetch is already declared as something else.
            assert step.degrades_without, (
                f"{step.name} imports a network client and declares neither io_args nor "
                "degrades_without, so its network use is undeclared"
            )


def _module_imports_network_client(path: pathlib.Path) -> bool:
    """True when *path* imports yfinance / requests / urllib / httpx at any level.

    Parsed, not string-matched: a mention in a docstring or comment is not an import -- the
    F17 lesson, where doc-string mentions were counted as usage and produced false positives.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return False
    clients = {
        "yfinance",
        "requests",
        "urllib",
        "httpx",
        "urllib3",
        "aiohttp",
        "socket",
        # feedparser is not a client itself, but it performs HTTP inside `.parse()` -- which is
        # how `compute_news_sentiment` fetched unnoticed through two earlier measurement passes
        # that stubbed only yfinance/requests. Omitting it is exactly the blind spot.
        "feedparser",
    }
    imported = {
        name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for name in (alias.name.split(".")[0] for alias in node.names)
    } | {
        (node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
    }
    return bool(imported & clients)


def test_no_production_call_site_supplies_an_injection_seam() -> None:
    """The change is only production-safe because nothing supplies the new seams.

    Every ``io_args`` parameter defaults to ``None``, and ``None`` means "fetch, as before".
    So the injections are inert in production *only while* no real call site passes one. If a
    call site ever starts supplying one, the pipeline silently switches from live data to
    whatever is injected -- a behaviour change that would be invisible in a green test run.

    Parsed from the real call sites, both entries, so this cannot drift. Found 10 call sites
    at the time of writing (5 in `main.py`, 5 in `backtest_runner.py`); the count is asserted
    non-zero so a broken parse cannot pass by finding nothing.
    """
    import importlib

    seams = {
        name: step.io_args[0]
        for name, step in ((s.name, s) for s in ordered_steps())
        if step.io_args
    }
    assert seams, "no step declares io_args; the declaration has been removed"

    checked = 0
    for entry in ("main.py", "backtest_runner.py"):
        tree = ast.parse((_REPO_ROOT / entry).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in seams:
                continue
            checked += 1
            supplied = {k.arg for k in node.keywords if k.arg}
            # Positional args bind to the leading parameters; the seam is never one of them
            # (it is appended last), but count them so the check stays correct if that moves.
            positional = [a for a in node.args[1:] if not isinstance(a, ast.Starred)]
            params = list(
                inspect.signature(
                    importlib.import_module(_module_of(name)).__dict__[name]
                ).parameters
            )[1:]
            supplied |= set(params[: len(positional)])

            assert seams[name] not in supplied, (
                f"{entry}:{node.lineno} supplies {seams[name]!r} to {name}. That switches the "
                "pipeline from live data to an injected frame. If this is intended, it is a "
                "production behaviour change and needs its own byte-identical evidence."
            )

    assert checked >= 10, (
        f"only {checked} call sites of the io-declaring steps were found across main.py and "
        "backtest_runner.py; the parser may have broken and would pass vacuously"
    )


def _module_of(name: str) -> str:
    """Module path for a registered step name."""
    for step in ordered_steps():
        if step.name == name:
            return step.fn.__module__
    raise KeyError(name)


def test_production_call_sites_supply_every_declared_input() -> None:
    """RETRACTION GUARD for an overstated claim in commit 2af5481.

    That commit's message implied the silent degradation was a live production problem. It is
    not: every real call site in main.py supplies all the declared inputs. The degradation I
    measured came from MY synthetic pipeline run, where I had not supplied them.

    This test parses the real call sites and asserts each one supplies what its step declares,
    so the claim stays honest. If a real call site ever stops supplying a declared input, this
    fails -- which is the case the diagnostic genuinely exists for.
    """
    import inspect

    src = (_REPO_ROOT / "main.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    declared = {s.name: set(s.degrades_without) for s in ordered_steps() if s.degrades_without}
    fns = {s.name: s.fn for s in ordered_steps()}

    checked = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        if name not in declared:
            continue
        supplied = {k.arg for k in node.keywords if k.arg}
        n_positional = len(node.args) - 1
        if n_positional > 0:
            names = [
                p.name
                for p in list(inspect.signature(fns[name]).parameters.values())[1:]
                if p.kind
                in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            supplied |= set(names[:n_positional])
        missing = declared[name] - supplied
        assert not missing, (
            f"main.py's call to {name} does not supply {sorted(missing)}, which the step "
            f"declares as degrading silently. Commit 2af5481's retraction assumed every real "
            f"call site was fully supplied; if that changed, the diagnostic now has real work."
        )
        checked += 1

    assert checked >= 5, (
        f"only {checked} degrading steps found in main.py; the parser may have broken"
    )
