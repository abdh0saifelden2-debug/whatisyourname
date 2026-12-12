# ADR-003: Explicit registration, no package auto-discovery

## Status

Accepted — 2026-12.

## Context

Qlib's `find_all_classes` walks a package with `pkgutil` and returns every class
inheriting from a base type. Adopting it would mean a new model file registers
itself without editing a central list.

Our probe registry records more than a name: it records **how the model must be
fed** (`series` / `cache` / `none`), whether it is slow, whether it carries
state, and what `model_name` to expect when it genuinely runs rather than
silently degrades.

## Decision

Registration is explicit. Every component states its `input_kind` and its adapter.

## Consequences

**Positive**

- No model can be probed without a human having said how to feed it. That
  declaration is exactly what caught `fit_lstm` being fed a DataFrame and
  raising `float(np.std(DataFrame))`.
- The registry stays readable: 26 `MODELS.register(...)` calls, each one
  self-describing.

**Negative**

- A new model is invisible to the probe until registered. Mitigated by a test
  that asserts the registry is non-empty and by the CLI listing every component.

## Distinction worth recording

Explicit registration is **not** the same as "hardcoding". The rejected option was
*discovery*, not *declaration*. A decorator-based registration
(`@register_component(...)`) would also be explicit and remains available if the
central list ever becomes unwieldy.
