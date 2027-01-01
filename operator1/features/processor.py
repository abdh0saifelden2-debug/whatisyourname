"""A declared contract for the feature-compute layer.

The 21 ``compute_*`` functions in this package grew without one, and measurement
shows three separate inconsistencies:

* **Return shape** — three kinds: a ``DataFrame`` (``compute_behavioral_signals``),
  a ``(DataFrame, Result)`` tuple (``compute_macro_quadrant``), and a bare
  ``None`` for "nothing to do" (8 modules; ``options_signals`` alone has 19 such
  returns).
* **Input** — 17 take the cache frame as the first argument; **4 do not**: they
  are pure computations over other inputs (``compute_supply_chain_stress``,
  ``compute_product_weighted_conflict_exposure``, ``compute_linked_aggregates``,
  ``compute_relative_metrics``).
* **Properties** — nothing declares whether a step mutates its input, or whether
  it may run at inference time. A caller cannot tell from a signature, which is
  the same class of defect as reading a column no writer produces: a convention
  everything believes and nothing checks.

This module gives the layer a name, a shape, and two honest properties. It is
modelled on Qlib's ``Processor`` (``apply`` / ``readonly`` / ``is_for_infer``),
which is deliberately narrow for exactly this reason.

Design notes
------------
``Processor`` is a **Protocol**, not an ABC, because the existing functions must
be adopted without editing them: a 21-signature refactor would couple this work
to the ``main.py``/``backtest_runner.py`` parity problem. New code should
subclass :class:`BaseStep` instead, which *does* enforce the contract.

``FnStep`` carries an ``on_result`` sink. Qlib's ``Processor`` returns a single
object because Qlib's processors produce no side results; ours do
(``MacroQuadrantResult`` and friends are consumed downstream). Adopting the
protocol without a sink would silently drop half of what those functions return.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Container, Iterable
from dataclasses import dataclass, field, is_dataclass, replace
from typing import Any, Protocol, runtime_checkable

import pandas as pd

__all__ = [
    "BaseStep",
    "FnStep",
    "Processor",
    "StepResult",
    "is_cache_transformer",
    "run_steps",
]


@runtime_checkable
class Processor(Protocol):
    """A named step over the cache frame.

    Mirrors Qlib's ``Processor``: an object with a name, a transforming call, and
    two declared properties a caller can rely on without reading the body.
    """

    name: str

    def apply(self, cache: pd.DataFrame) -> pd.DataFrame:
        """Return the transformed frame. Must not mutate the input."""

    def readonly(self) -> bool:
        """True when :meth:`apply` never writes to its input."""

    def is_for_infer(self) -> bool:
        """False when this step may only run inside a training window."""


class BaseStep(ABC):
    """ABC for *new* steps, so the contract is enforced rather than assumed.

    A :class:`~typing.Protocol` lets existing functions satisfy the shape by
    accident; new code should not be able to.
    """

    name: str = ""

    @abstractmethod
    def apply(self, cache: pd.DataFrame) -> pd.DataFrame:
        """Return the transformed frame."""

    def readonly(self) -> bool:
        """Default ``False``: assuming read-only is the unsafe direction.

        A wrong ``True`` makes a caller pass a copy and discard the result,
        losing mutations silently. ``FnStep`` overrides this from measurement.
        """
        return False

    def is_for_infer(self) -> bool:
        """Default ``True``; override when the step peeks at future data."""
        return True

    def __call__(self, cache: pd.DataFrame) -> pd.DataFrame:
        return self.apply(cache)


@dataclass
class StepResult:
    """A step's side result, captured so it is not lost when the frame passes on."""

    name: str
    value: Any


@dataclass
class FnStep(BaseStep):
    """Adapt an existing ``compute_*`` function to the :class:`Processor` shape.

    Handles all three measured return shapes:

    * ``DataFrame``        -- returned as the new frame
    * ``(DataFrame, X)``   -- frame returned, ``X`` handed to ``on_result``
    * ``None``             -- treated as "nothing to do"; the input passes through

    ``None`` is legitimate here, not a failure: 8 modules return it when their
    input is empty. Raising instead would break them, which is why the earlier
    draft of this adapter was wrong.
    """

    fn: Callable[..., Any]
    name: str
    # A field and a method cannot share a name -- the method would shadow the
    # field. The stored flag is ``is_readonly``; the protocol method is
    # ``readonly()``.
    is_readonly: bool = False  # measured, never assumed; see tests
    infer_safe: bool = True
    on_result: Callable[[Any], None] | None = None
    # Extra arguments for steps that need more than the frame: ``options_signals``
    # wants a ticker, ``product_metrics`` a segment dict, ``six_proxies`` a
    # profile. Kept as two separate slots because mixing them into one dict means
    # a caller cannot tell whether a name will bind positionally or by keyword --
    # and getting that wrong fails at call time, not at construction.
    extra_args: tuple[Any, ...] = ()
    kwargs: dict[str, Any] = field(default_factory=dict)

    #: Names of parameters this step CANNOT run without, beyond ``cache``.
    #:
    #: This exists because ``kwargs={}`` was an unverified claim. Measured on the real
    #: registry: 3 of 17 steps raise ``TypeError`` when driven through ``apply()``
    #: (``compute_options_signals`` needs ``ticker``, ``compute_six_proxies`` needs
    #: ``profile``, ``compute_product_metrics`` needs ``segment_data``), and 11 more
    #: "succeed" with silently absent inputs -- ``compute_news_sentiment`` skipped its news
    #: fetch, ``compute_peer_ranking`` ran with no caches. See
    #: ``plans/rung3-adoption-measured-plan.md``.
    #:
    #: Declaring the names turns that into a contract: :meth:`apply` raises a *named* refusal
    #: rather than the wrapped function's bare ``TypeError`` or, worse, computing without the data.
    required_args: tuple[str, ...] = ()

    #: Optional parameters whose ABSENCE does not raise but silently degrades the result.
    #:
    #: `required_args` catches the 3 steps that raise TypeError without input. It cannot catch
    #: the other half of the measured problem: 12 steps have defaulted parameters, so they run,
    #: return a frame, and quietly skip real work --
    #:
    #:     compute_news_sentiment  symbol=""        -> "No symbol for sentiment -- skipping news fetch"
    #:     compute_peer_ranking    linked_caches=None -> "No linked entity caches available"
    #:
    #: (Note the first line names `symbol`, not `llm_client`. `llm_client` is also declared,
    #: but it does NOT gate the fetch: a call with `symbol="AAPL"` and no `llm_client` still
    #: fetched 13 live articles. Declaring a parameter here says "absence degrades the result",
    #: not "absence prevents I/O" -- that is `io_args` below.)
    #:
    #: A green run therefore cannot distinguish "computed" from "skipped". Declaring the names
    #: lets a caller assert it supplied them (see :meth:`degraded_fields`), so a pipeline
    #: run can be checked for silent degradation rather than trusted.
    degrades_without: tuple[str, ...] = ()

    #: Optional parameters whose absence makes this step **reach the network**.
    #:
    #: A third category, distinct from the two above:
    #:
    #:     required_args     absent -> raises (cannot run at all)
    #:     degrades_without  absent -> runs, silently skips work
    #:     io_args           absent -> runs, and FETCHES
    #:
    #: Measured: **5** of 17 steps fetch, each once per run --
    #:
    #:     compute_cross_asset_signals      yf.download   (SPY + sector ETFs + cross-asset)
    #:     compute_options_signals          yf.Ticker     (chain, VIX/VIX3M, SKEW)
    #:     compute_event_calendar_features  yf.Ticker     (next earnings date)
    #:     compute_six_proxies              requests.get  (SIX management transactions)
    #:     compute_news_sentiment           feedparser    (Google News RSS)
    #:
    #: Because they fetch inside themselves, their output depends on fetch timing, so the same
    #: input does not produce the same frame twice: measured, only 1 of 4 repeated trial pairs
    #: agreed, the deciding column being ``cross_asset_stress``.
    #:
    #: Supplying these parameters removes the network call. It does not by itself make every
    #: step deterministic -- a step may also read the wall clock (``event_calendar`` reads
    #: ``date.today()`` unless ``reference_date`` is supplied) -- so a fully reproducible run
    #: supplies those too.
    io_args: tuple[str, ...] = ()

    def _supplied_names(self) -> set[str]:
        """Names this step was given, by keyword or positionally.

        One implementation for the three declaration checkers below. They had a copy each
        while this was being built; three copies of a rule is three places for it to drift,
        and the whole point of the declarations is that they cannot drift from the code.

        Defined before its callers so the class reads top-down.
        """
        supplied = set(self.kwargs)
        # Positional extras bind to the leading required parameters in signature order, so
        # they satisfy that many names.
        if self.extra_args:
            try:
                import inspect

                positional = [
                    p.name
                    for p in list(inspect.signature(self.fn).parameters.values())[1:]
                    if p.kind
                    in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    )
                ]
                supplied.update(positional[: len(self.extra_args)])
            except (TypeError, ValueError):
                # INTENTIONAL: reflection over a step function's extra_args failed, so no extra names
                # are marked as supplied -- the conservative direction.
                pass
        return supplied

    def missing_io(self) -> list[str]:
        """Declared ``io_args`` names this step was NOT given -- i.e. it will fetch.

        Empty means this run supplies everything the step would otherwise fetch. A caller that
        needs reproducibility (a test, or a replayable run) must supply every name here; a
        caller that wants today's live behaviour supplies none, which is the default and
        leaves production unchanged.
        """
        supplied = self._supplied_names()
        return [n for n in self.io_args if n not in supplied]

    def missing_required(self) -> list[str]:
        """Required parameter names this step was NOT given. Empty when runnable."""
        supplied = self._supplied_names()
        return [n for n in self.required_args if n not in supplied]

    def degraded_fields(self) -> list[str]:
        """Declared `degrades_without` names that were NOT supplied.

        These do not raise on `apply()` -- the wrapped function defaults them and silently
        skips work. A non-empty list means this step produced a result with less than its full
        input, which a caller may legitimately accept but should never assume away.
        """
        supplied = self._supplied_names()
        return [n for n in self.degrades_without if n not in supplied]

    def apply(self, cache: pd.DataFrame) -> pd.DataFrame:
        """Run the wrapped function and normalise its three possible shapes.

        Refuses when a declared ``required_args`` name was not supplied. Deliberately NOT a
        silent skip: a step that cannot run must say so, because the alternative measured
        here was 11 steps computing without their inputs and reporting success.
        """
        _missing = self.missing_required()
        if _missing:
            raise TypeError(
                f"step {self.name!r} requires {list(self.required_args)} but was not given "
                f"{_missing}; pass them via kwargs= or run_steps(provide=...). Running without "
                "them would compute on absent inputs and report success."
            )
        out = self.fn(cache, *self.extra_args, **self.kwargs)
        if out is None:
            return cache
        if isinstance(out, tuple):
            frame = out[0] if out else cache
            if len(out) > 1 and self.on_result is not None:
                self.on_result(out[1])
            return frame if isinstance(frame, pd.DataFrame) else cache
        return out if isinstance(out, pd.DataFrame) else cache

    def readonly(self) -> bool:
        return self.is_readonly

    def is_for_infer(self) -> bool:
        return self.infer_safe

    def __call__(self, cache: pd.DataFrame) -> pd.DataFrame:
        return self.apply(cache)


def is_cache_transformer(fn: Callable[..., Any]) -> bool:
    """True when *fn*'s first parameter is the cache frame.

    Measured distinction, not a guess: 17 of the 21 ``compute_*`` functions take
    the frame first, and 4 are pure computations over other inputs
    (``compute_supply_chain_stress``, ``compute_product_weighted_conflict_exposure``,
    ``compute_linked_aggregates``, ``compute_relative_metrics``). The 4 must not
    be registered as pipeline steps, because there is no frame to give them.
    """
    import inspect

    try:
        params = list(inspect.signature(fn).parameters.values())
    except (TypeError, ValueError):
        return False
    if not params:
        return False
    first = params[0]
    name = first.name.lower()
    # Only the canonical cache-frame names. Deliberately EXCLUDES ``target_daily``
    # and ``target_cache``: those are the first parameters of
    # compute_linked_aggregates and compute_relative_metrics, which are pure
    # computations over a target frame *plus other inputs* -- passing them a
    # single cache frame would be wrong. Caught by a test, not by reasoning.
    if name not in {"cache", "df"}:
        return False
    # Accept an unannotated frame, or one annotated as a DataFrame.
    annotation = first.annotation
    if annotation is inspect.Parameter.empty:
        return True
    text = getattr(annotation, "__name__", str(annotation))
    return "DataFrame" in text


def run_steps(
    cache: pd.DataFrame,
    steps: Iterable[Processor],
    *,
    provide: dict[str, dict[str, Any]] | None = None,
    tolerate: Container[str] | None = None,
    monitor: Any = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Apply *steps* in order, returning the frame and any side results.

    Order is semantic, not cosmetic: ``compute_derived_variables`` must run before
    the modules that read its columns. The caller supplies the order; this
    function does not sort, because a wrong order is a bug, not a preference.

    Parameters
    ----------
    provide:
        Per-step arguments, ``{step_name: {param: value}}``. Ported from Qlib's
        ``init_instance_by_config``, which resolves ``cls_kwargs`` from config and calls
        ``klass(**cls_kwargs, **kwargs)`` (``qlib/utils/mod.py:235-238``). Any declared
        parameter a step is missing and that appears here is bound by keyword; a step still
        missing a declared ``required_args`` name raises, and the message says which.

        Supplying values here rather than at registration matters: the real values are
        per-run Python locals (``target_profile``, ``llm_client``, ``_peer_caches``), not
        constants, so they cannot live in the step registry.

    tolerate:
        Step names whose failure is EXPECTED and may be skipped. **A failure not named here
        raises.** Default ``None`` means nothing is tolerated.

        This is the arrangement, not a convenience. Before it existed, production called the
        steps by hand at 18 sites and each site decided on its own whether to swallow a
        failure -- which is how `backtest_runner.py` came to have 34 broad silent
        ``except ...: pass`` while `main.py` had none, and why the two entry points could
        diverge without anyone noticing (R27). Here a caller can only tolerate a failure by
        **naming the step**, which is greppable and countable by a test.

    monitor:
        An object with the `monitoring.step_monitor.StepMonitor` shape, or ``None``. Every step
        gets a record: name, duration, ok/tolerated, subsystem, exception type, and whether it
        ran degraded or fetched. Surviving `results["monitor"]` is what makes "step 7 failed and
        steps 8-12 still ran" answerable after the fact, instead of a single log line.
    """
    from operator1.monitoring.step_monitor import (
        NullMonitor,
        StepRecord,
        error_type_of,
        log_failure,
        subsystem_of,
    )

    frame = cache
    results: dict[str, Any] = {}
    provided = provide or {}
    tolerated = set(tolerate or ())
    mon = monitor if monitor is not None else NullMonitor()
    mon.start()

    #: ``{step_name: [unsupplied declared inputs]}``, surfaced under
    #: ``results["degraded_steps"]`` when non-empty. Empty is the normal case: a fully
    #: supplied pipeline reports nothing, which is what makes a non-empty value meaningful.
    _degradation: dict[str, list[str]] = {}

    for step in steps:
        name = getattr(step, "name", "")
        supplied = provided.get(name, None)
        if supplied and hasattr(step, "kwargs"):
            # Bind per-run values onto this step's kwargs without mutating the registry
            # entry, so a second run with different inputs cannot inherit the first's.
            merged = {**getattr(step, "kwargs", {}), **supplied}
            step = replace(step, kwargs=merged) if is_dataclass(step) else step
        _supplied = set(getattr(step, "kwargs", {}) or {})

        # Record what the step WILL do without, BEFORE it runs. A step declared
        # `degrades_without` that was not fully supplied still runs -- it just does less work --
        # so the only way to know is to ask first and keep the answer (F09/F11/F24).
        _degraded = [n for n in getattr(step, "degrades_without", ()) if n not in _supplied]
        if _degraded:
            _degradation.setdefault(name, []).extend(_degraded)

        record = StepRecord(
            name=name,
            degraded=list(_degraded),
            fetched=list(getattr(step, "missing_io", list)()),
        )
        started = time.perf_counter()
        try:
            frame = step.apply(frame)
        except Exception as exc:
            record.duration = time.perf_counter() - started
            record.ok = False
            record.error_type = error_type_of(exc)
            record.subsystem = subsystem_of(exc)
            record.tolerated = name in tolerated
            mon.record(record)
            log_failure(record)
            if not record.tolerated:
                mon.finish()
                results["monitor"] = mon.as_dict()
                raise
        else:
            record.duration = time.perf_counter() - started
            mon.record(record)
            # R529: this loop read `step._captured`, an attribute NO step class declares
            # (`BaseStep` has no such field, `FnStep` has none) and nothing in the repo ever
            # assigns -- the phantom-getattr class R528 recorded, here marked
            # `# pragma: no cover` so it could never be noticed. The documented sink for a
            # step's side result is `FnStep.on_result` (module docstring, and
            # `tests/test_feature_processor.py::test_run_steps_preserves_order_and_collects_results`
            # drives it), so the loop was dead code, not a lost capability. Removed rather
            # than invented: wiring a capture would need a new field on the step protocol,
            # which is a model change (rules 6-8), not a cleanup.

    mon.finish()
    if _degradation:
        results["degraded_steps"] = _degradation
    results["monitor"] = mon.as_dict()
    return frame, results
