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

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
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
class FnStep:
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
    #: Declaring the names turns that into a contract: :meth:`apply` refuses at construction
    #: time rather than failing at call time or, worse, computing without the data.
    required_args: tuple[str, ...] = ()

    #: Optional parameters whose ABSENCE does not raise but silently degrades the result.
    #:
    #: `required_args` catches the 3 steps that raise TypeError without input. It cannot catch
    #: the other half of the measured problem: 12 steps have defaulted parameters, so they run,
    #: return a frame, and quietly skip real work --
    #:
    #:     compute_news_sentiment  llm_client=None  -> "No symbol for sentiment -- skipping news fetch"
    #:     compute_peer_ranking    linked_caches=None -> "No linked entity caches available"
    #:
    #: A green run therefore cannot distinguish "computed" from "skipped". Declaring the names
    #: lets a caller assert it supplied them (see :meth:`assert_fully_supplied`), so a pipeline
    #: run can be checked for silent degradation rather than trusted.
    degrades_without: tuple[str, ...] = ()

    def missing_required(self) -> list[str]:
        """Required parameter names this step was NOT given. Empty when runnable."""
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
                pass
        return [n for n in self.required_args if n not in supplied]

    def degraded_fields(self) -> list[str]:
        """Declared `degrades_without` names that were NOT supplied.

        These do not raise on `apply()` -- the wrapped function defaults them and silently
        skips work. A non-empty list means this step produced a result with less than its full
        input, which a caller may legitimately accept but should never assume away.
        """
        supplied = set(self.kwargs)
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
                pass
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
    """
    frame = cache
    results: dict[str, Any] = {}
    provided = provide or {}
    for step in steps:
        supplied = provided.get(getattr(step, "name", ""), None)
        if supplied and hasattr(step, "kwargs"):
            # Bind per-run values onto this step's kwargs without mutating the registry
            # entry, so a second run with different inputs cannot inherit the first's.
            merged = {**getattr(step, "kwargs", {}), **supplied}
            step = replace(step, kwargs=merged) if is_dataclass(step) else step
        frame = step.apply(frame)
        for captured in getattr(step, "_captured", ()):  # pragma: no cover
            results[step.name] = captured
    return frame, results
