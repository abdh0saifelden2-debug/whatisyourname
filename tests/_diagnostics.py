"""Diagnostics for the mistakes this project actually made — no skip gatekeeping.

## What this is, and what it deliberately is NOT

The operator's challenge was: *"research Qlib for what they have in that regard as I don't
trust you to build anything without an expert reference."* The answer changed the design.

**Qlib does not regulate skips at all.** Read at source (`microsoft/qlib@main`):
`tests/conftest.py` (85 lines) and `tests/pytest.ini` (8 lines) contain no skip hook, no
justification registry and no audit flag; `test_qlib_from_source.yml` and
`test_qlib_from_source_slow.yml` run plain `pytest . -m "not slow"` and `pytest . -m "slow"`.
Qlib solves the problem **structurally** instead:

* real fixtures built into `tmp_path` (`workflow_context` writes a synthetic market), so tests
  do not skip for want of data;
* `collect_ignore` for platform impossibilities (`tests/conftest.py:7-16`), so an unrunnable
  test is **never collected** rather than collected-and-skipped;
* CI running the suite **twice by marker**, so anything excluded from one pass is included in
  the other.

So the skip-audit registry I first wrote was an invention, and a strictly weaker idea than
Qlib's: a registry **permits** a hole where Qlib's structure closes it. That code is deleted.
`tests/pytest.ini` now ports the marker declarations, and CI runs both marker passes.

## What remains here: diagnostics for observed, real mistakes

These helpers exist because of bugs that actually happened in this repo, and they are the
"debugger" that reports what went wrong instead of leaving a bare exception:

* ``getattr(obj, "start_index", -999)`` returned the default for **every** object because the
  real field is ``start_idx`` — so a test failed with "planted duplicate at 120 not among
  [-999, -999, ...]", which reads as a DTW defect and was a typo. → :func:`require_attr`
* ``float(res.copula_correlation)`` — the field is a **nested dict** (a correlation matrix).
  → :func:`describe`
* ``bar.open`` over what is actually a single ``OHLCCandle``, not a list. → :func:`describe`
* ``run_genetic_optimization(n_features=..., objective=...)`` when the real signature is
  ``(cache, forecast_result, population_size=...)``. → :func:`call_with_hint`, plus
  :func:`call_try_kwargs`

``call_try_kwargs`` is the one piece ported *directly* from Qlib: `utils/mod.py:237-243`
calls ``klass(**cls_kwargs, **try_kwargs, **kwargs)`` and, on ``TypeError``, retries with only
``cls_kwargs``/``kwargs`` — a principled degrade that drops the optional arguments rather than
masking the failure with a default.
"""

from __future__ import annotations

import contextlib
import dataclasses
import inspect
from typing import Any

# ---------------------------------------------------------------------------
# Strict attribute / field / signature access
# ---------------------------------------------------------------------------


def describe(obj: Any, *, name: str | None = None) -> str:
    """A one-block, human-readable description of what ``obj`` actually is.

    This is the answer to "what did I get wrong?" without another guessing round: the
    real type, its dataclass fields, its public methods, and its call signature.
    """
    label = name or getattr(type(obj), "__name__", "object")
    out = [f"{label}: type={type(obj).__name__}"]
    # A dataclass INSTANCE and a dataclass CLASS both expose `fields`; one branch covers
    # both (my first version had two identical branches, which ruff correctly flagged).
    if dataclasses.is_dataclass(obj):
        with contextlib.suppress(TypeError):
            out.append(f"  fields = {[f.name for f in dataclasses.fields(obj)]}")
    if isinstance(obj, dict):
        keys = list(obj)[:10]
        out.append(f"  dict keys = {keys}{' ...' if len(obj) > 10 else ''}")
        if keys:
            out.append(f"  first value type = {type(obj[keys[0]]).__name__}")
    elif isinstance(obj, (list, tuple)):
        out.append(f"  sequence len={len(obj)}")
        if obj:
            out.append(f"  first element type = {type(obj[0]).__name__}")
            if dataclasses.is_dataclass(obj[0]):
                out.append(
                    f"  first element fields = {[f.name for f in dataclasses.fields(obj[0])]}"
                )
    if callable(obj) and not isinstance(obj, type):
        with contextlib.suppress(TypeError, ValueError):
            out.append(f"  signature = {inspect.signature(obj)}")
    elif isinstance(obj, type):
        with contextlib.suppress(TypeError, ValueError):
            out.append(f"  __init__ signature = {inspect.signature(obj.__init__)}")
        out.append(f"  public attrs = {[a for a in dir(obj) if not a.startswith('_')][:12]}")
    return "\n".join(out)


def describe_callable(fn: Any) -> str:
    """The real signature, plus the module and file it came from."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError) as exc:
        return f"{fn!r}: signature unavailable ({exc})"
    module = getattr(fn, "__module__", "?")
    qual = getattr(fn, "__qualname__", getattr(fn, "__name__", "?"))
    return f"{module}.{qual}{sig}"


def require_attr(obj: Any, name: str) -> Any:
    """Get ``obj.name`` or raise with the object's REAL field list.

    Deliberately not ``getattr(obj, name, default)``: a default silently turns a
    misremembered name into a value, and the test then fails somewhere unrelated. This
    failed for real — ``getattr(analog, "start_index", -999)`` produced
    "planted duplicate at 120 not among [-999, -999, -999, -999, -999]", which reads as a
    DTW defect and was a field-name typo.
    """
    if hasattr(obj, name):
        return getattr(obj, name)
    fields = [f.name for f in dataclasses.fields(obj)] if dataclasses.is_dataclass(obj) else None
    if fields is not None:
        raise AttributeError(
            f"{type(obj).__name__} has no attribute {name!r}. Real fields: {fields}"
        )
    real = [a for a in dir(obj) if not a.startswith("_")]
    hint = [a for a in real if name.strip("_")[:4] in a]
    raise AttributeError(
        f"{type(obj).__name__} has no attribute {name!r}. "
        f"Public attrs: {real[:12]}" + (f". Did you mean one of {hint}?" if hint else "")
    )


def require_fields(obj: Any, *names: str) -> None:
    """Assert a dataclass/object carries every named field, naming what it does have."""
    fields = [f.name for f in dataclasses.fields(obj)] if dataclasses.is_dataclass(obj) else None
    if fields is None:
        available = [a for a in dir(obj) if not a.startswith("_")]
        missing = [n for n in names if not hasattr(obj, n)]
        if missing:
            raise AttributeError(
                f"{type(obj).__name__} missing {missing}; public attrs = {available[:16]}"
            )
        return
    missing = [n for n in names if n not in fields]
    if missing:
        raise AttributeError(f"{type(obj).__name__} missing {missing}. Real fields: {fields}")


def call_with_hint(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Call ``fn``; on TypeError, re-raise with the real signature attached.

    Catches the "unexpected keyword argument" class, which cost several wrong-hypothesis
    cycles: ``run_genetic_optimization(n_features=..., objective=...)`` is really
    ``(cache, forecast_result, population_size=...)``.
    """
    try:
        return fn(*args, **kwargs)
    except TypeError as exc:
        raise TypeError(f"{exc}\n  actual signature: {describe_callable(fn)}") from exc


def call_try_kwargs(fn: Any, args: tuple = (), kwargs: dict | None = None, **decorate: Any) -> Any:
    """Call ``fn`` passing optional ``decorate`` kwargs, degrading on TypeError.

    Ported from `microsoft/qlib` `utils/mod.py:237-243` (`init_instance_by_config`):

        try:
            return klass(**cls_kwargs, **try_kwargs, **kwargs)
        except (TypeError,):
            # TypeError for handling errors like
            #   1: `XXX() got multiple values for keyword argument 'YYY'`
            #   2: `XXX() got an unexpected keyword argument 'YYY'`
            return klass(**cls_kwargs, **kwargs)

    Qlib's point is that the *optional* arguments are dropped and the call is retried, rather
    than the failure being swallowed by a sentinel default. If the retry also fails, this
    re-raises with the real signature attached, so the next step is a fix and not a guess.
    """
    kwargs = dict(kwargs or {})
    try:
        return fn(*args, **kwargs, **decorate)
    except TypeError:
        try:
            return fn(*args, **kwargs)
        except TypeError as exc:
            raise TypeError(f"{exc}\n  actual signature: {describe_callable(fn)}") from exc
