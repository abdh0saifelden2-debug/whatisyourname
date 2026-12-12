# ADR-001: Register components in code, not by string in config

## Status

Accepted — 2026-12.

## Context

Qlib resolves components from `"module.ClassName"` strings in YAML, so users can
supply plugins at runtime without editing code. We evaluated adopting that for
`operator1/model_probe.py`, which had 26 models spread across six parallel
structures and a 149-line `if name == "..."` dispatch.

## Decision

Registrations are **code references**, not strings:

```python
MODELS.register(
    Component(
        name="fit_ets",
        call=lambda data, **kw: fit_ets(data, n_forecast=kw.get("n_forecast", 21)),
        input_kind="series",
    )
)
```

## Consequences

**Positive**

- A refactor that renames a model breaks at import, not silently at probe time.
- The registration is greppable and readable — `grep fit_ets` finds every site.
- A typo cannot resolve to a *different* model: there is no dynamic name lookup
  to typo.
- We still get the benefit that motivated the change: one declaration per
  component instead of six parallel dictionaries.

**Negative**

- Adding a model requires editing `model_probe.py` rather than dropping a YAML
  file. That is a real loss of flexibility, and it is accepted because our model
  set is fixed and domain-specific rather than user-extensible.

## Alternatives considered

**YAML `{class: ..., kwargs: ...}`** — rejected. Our components are ours; the
runtime indirection buys flexibility we do not need and costs the ability to see
at a glance what a probe will call.

**Auto-discovery by walking packages** (Qlib's `find_all_classes`) — rejected
separately in ADR-003.
