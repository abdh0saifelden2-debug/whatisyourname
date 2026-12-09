"""One declaration per component, instead of six parallel dictionaries.

## Why this module exists

``operator1/model_probe.py`` used to register 26 models across **six** structures
that had to be kept in sync by hand:

    _SERIES_MODELS       7   which models take a price series
    _CACHE_MODELS       14   which take a daily cache
    _NO_INPUT_MODELS     5   which build their own input
    SLOW                  4   runtime classification
    STATEFUL              1   determinism caveat
    EXPECTED_MODEL_NAME   2   fallback detection

plus a 149-line ``_dispatch()`` holding 26 ``if name == "..."`` branches. Adding
one model meant editing up to six places, and forgetting one failed *silently*: a
model listed in a set but missing from the dispatch raised ``KeyError`` only at
probe time, and one missing from ``SLOW`` merely took minutes.

This is Qlib's ``Registry`` + ``get_callable_kwargs`` idea. What is adopted is the
*shape* -- one record per component, one lookup, one place to add a model.

## What is deliberately not adopted

Qlib resolves components from ``"module.ClassName"`` strings so that users can
supply plugins at runtime. Ours are ours, so a component stores a **callable**.
That difference matters:

* a string can resolve to the wrong class after a refactor, silently;
* a callable is greppable, type-checks, and fails at import rather than at probe.

Registration is also explicit rather than discovered by walking packages
(Qlib's ``find_all_classes``). Each model has to state *how it is fed*, and
auto-discovery would erase that statement.

## The lambda carries the adapter, not the model

Some models need pre-processing that belongs to the probe, not to the registry:

* ``fit_garch`` takes returns, so the adapter converts the price series;
* ``select_features_mrmr`` needs a column list chosen from the cache;
* ``compute_ownership_contagion`` needs synthetic holder fixtures.

Those transformations live inside each ``call`` lambda. The registry stores only
"how do I invoke this for a probe", never "how does this model work".
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

__all__ = ["Component", "InputKind", "Registry"]

#: How the probe must feed a component.
InputKind = Literal["series", "cache", "none"]


@dataclass(frozen=True)
class Component:
    """One probeable component.

    Attributes
    ----------
    name:
        Registry key. Matches the callable's public name.
    call:
        Adapter invoked as ``call(data, **kwargs)``. It imports lazily and
        performs any pre-processing specific to this model, then calls the real
        implementation. Keeping the import inside the lambda preserves the
        probe module's cheap import cost.
    input_kind:
        ``"series"`` (price array), ``"cache"`` (daily DataFrame), or ``"none"``
        (the adapter builds its own fixtures, so no shared input applies).
    slow:
        Takes minutes rather than seconds. A scheduling hint for the CLI, never
        an exclusion.
    stateful:
        Carries state between calls, so "same input twice gives the same output"
        holds only from a fresh object. Recorded so the difference is explicit
        rather than looking like nondeterminism.
    expected_model_name:
        The ``model_name`` the implementation reports when it genuinely runs.
        A probe can only distinguish "the real model ran" from "it silently
        degraded" by comparing against this.
    description:
        One line for the CLI listing.
    """

    name: str
    call: Callable[..., Any]
    input_kind: InputKind
    slow: bool = False
    stateful: bool = False
    expected_model_name: str | None = None
    description: str = ""


class Registry:
    """A name -> :class:`Component` map with useful failure messages."""

    def __init__(self) -> None:
        self._items: dict[str, Component] = {}

    def register(self, component: Component) -> Component:
        """Add *component*, refusing duplicates rather than overwriting.

        A silent overwrite is how two registrations of the same name drift apart;
        the second wins and the first is dead with no symptom.
        """
        if component.name in self._items:
            raise ValueError(
                f"component {component.name!r} is already registered. "
                "Give it a distinct name or remove the duplicate registration."
            )
        self._items[component.name] = component
        return component

    def get(self, name: str) -> Component:
        """Return the component named *name*.

        Raises
        ------
        KeyError
            If unknown, with close matches suggested so a typo is obvious
            rather than a bare ``KeyError('fit_etss')``.
        """
        try:
            return self._items[name]
        except KeyError:
            suggestions = self._close_matches(name)
            hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
            raise KeyError(f"no component named {name!r} is registered.{hint}") from None

    def _close_matches(self, name: str, limit: int = 3) -> list[str]:
        """Names within a small edit distance, for the error message."""
        lowered = name.lower()
        scored: list[tuple[int, str]] = []
        for candidate in self._items:
            low = candidate.lower()
            # Cheap substring/prefix signals first; they catch real typos.
            if lowered in low or low in lowered:
                scored.append((0, candidate))
                continue
            common = len(set(lowered) & set(low))
            if common >= max(3, len(low) // 2):
                scored.append((len(low) - common, candidate))
        scored.sort()
        return [candidate for _score, candidate in scored[:limit]]

    def names(self, *, kind: InputKind | None = None) -> list[str]:
        """All names, sorted, optionally filtered by input kind."""
        items = (
            self._items.values()
            if kind is None
            else (c for c in self._items.values() if c.input_kind == kind)
        )
        return sorted(c.name for c in items)

    def components(self, *, kind: InputKind | None = None) -> list[Component]:
        """All components, sorted by name, optionally filtered by input kind."""
        items = (
            self._items.values()
            if kind is None
            else (c for c in self._items.values() if c.input_kind == kind)
        )
        return sorted(items, key=lambda c: c.name)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name in self._items

    def __iter__(self) -> Iterator[Component]:
        return iter(self.components())

    def __len__(self) -> int:
        return len(self._items)
