"""Restricted unpickling for checkpoint artifacts.

## Why this module exists

``operator1/pipeline_state.py`` loaded checkpoints with bare ``pickle.load`` at
three sites (``_load_state``, ``load_mf_result``, ``load_mf_context``), all
reading from the run directory under ``cache/``. The Kaggle *dataset* is built
from the repo, and ``cache`` is excluded from it -- so the samples sitting in
``cache/kaggle/*/`` never ship. What does ship is this repo's source, which is
why the loaders here matter for any future artifact that arrives from a
download rather than from this working copy. Unpickling is arbitrary
code execution, so a tampered or substituted dataset is a code-execution vector
into an otherwise ordinary resume.

Qlib treats this as a first-class concern: ``RestrictedUnpickler`` plus an
explicit ``trusted`` flag that **defaults to False**, and a docstring that is
unambiguous about the failure mode:

    Implementations must not silently retry restricted loads with an
    unrestricted loader.

This module follows that shape exactly.

## The allowlist is measured, not guessed

I enumerated the globals real checkpoints reference before writing any of this:

* the shipped ``Q_result.pkl`` / ``D_result.pkl`` / ``M_result.pkl`` /
  ``W_result.pkl`` reference **2** distinct globals -- ``FrequencyResult`` and
  ``FrequencyContext``, both ours;
* a ``state_*.pkl`` holding a real ``ResampledCache`` (with a pandas DataFrame
  inside) references **11** -- that dataclass plus pandas/numpy reconstruction
  internals: ``DataFrame``, ``BlockManager``, ``_unpickle_block``,
  ``_reconstruct``, ``ndarray``, ``dtype``, ``slice``, ``_new_Index``,
  ``Index``, ``RangeIndex``.

So the surface is bounded and known. Anything outside it is either a corrupt
artifact or an attack, and both deserve the same answer: refuse, by name.

## Escape hatch

``OP1_UNSAFE_PICKLE=1`` (environment) or an explicit ``load_trusted()`` call
allows unrestricted loading. Each emits a warning, because an escape hatch that
is silent is just the old behaviour with extra steps.
"""

from __future__ import annotations

import logging
import os
import pickle
import warnings
from pathlib import Path
from typing import Any, BinaryIO

from operator1.rust_extension import rust_extension

logger = logging.getLogger(__name__)

# Module prefixes whose classes we persist deliberately.
#
# Only *prefixes* are listed: a specific class is not trusted because it is
# named, but because it comes from a module we ship. `torch` and `sklearn` are
# string prefixes so this module imports cleanly where they are not installed.
# R220: `builtins` is NOT a trusted module *prefix* -- it would admit every
# builtin, including exec/eval/__import__/open, which are exactly the
# code-execution vectors this allowlist exists to refuse (measured:
# `_is_allowed("builtins", "exec")` was True). The safe builtins are enumerated
# one by one in `_ALLOWED_EXACT` below; that is the intended granularity.
_ALLOWED_MODULE_PREFIXES = (
    "operator1",
    "collections",
    "copyreg",
    "datetime",
    "pathlib",
    "enum",
    "decimal",
    "uuid",
    "numpy",
    "pandas",
    "scipy",
    "sklearn",
    "statsmodels",
    "torch",
)

# Exact names that are safe regardless of the prefix rule above. These are the
# pickle reconstruction helpers pandas/numpy emit by dunder name.
_ALLOWED_EXACT = frozenset(
    {
        "builtins.set",
        "builtins.frozenset",
        "builtins.slice",
        "builtins.complex",
        "builtins.bytearray",
        "builtins.object",
        "builtins.list",
        "builtins.dict",
        "builtins.tuple",
        "builtins.int",
        "builtins.float",
        "builtins.str",
        "builtins.bool",
        "builtins.bytes",
        "_codecs.encode",
        "copyreg._reconstructor",
    }
)


class RestrictedUnpicklingError(pickle.UnpicklingError):
    """Raised when a pickle references a global outside the allowlist."""


def _is_allowed(module: str, name: str) -> bool:
    # R220: the Rust port is primary when the extension is installed; the body
    # below is the fallback and is kept behaviourally identical. The allowlist
    # itself stays HERE (single source of truth for the security-critical data).
    _rust = rust_extension()
    if _rust is not None:
        return _rust.is_allowed(module, name, _ALLOWED_MODULE_PREFIXES, _ALLOWED_EXACT)

    qualified = f"{module}.{name}"
    if qualified in _ALLOWED_EXACT:
        return True
    return any(
        module == prefix or module.startswith(prefix + ".") for prefix in _ALLOWED_MODULE_PREFIXES
    )


class RestrictedUnpickler(pickle.Unpickler):
    """An unpickler that refuses to import anything off the allowlist."""

    def find_class(self, module: str, name: str) -> Any:
        if _is_allowed(module, name):
            return super().find_class(module, name)
        raise RestrictedUnpicklingError(
            # R247: `{name!r}` printed `os.'system'` -- repr quotes around a plain
            # identifier. The message is the only place a user learns WHICH global was
            # refused, so it must read as `os.system`.
            f"Refusing to unpickle global {module}.{name}: its module is not on "
            "the allowlist in operator1/safe_pickle.py. If this artifact is "
            "genuinely trusted and you reviewed its contents, set "
            "OP1_UNSAFE_PICKLE=1 or call load_trusted(). Loading an artifact from "
            "a source you do not control can execute arbitrary code."
        )


def _unsafe_enabled() -> bool:
    return os.environ.get("OP1_UNSAFE_PICKLE", "").strip() in {"1", "true", "yes"}


def restricted_load(source: BinaryIO | Path | str) -> Any:
    """Load *source* through :class:`RestrictedUnpickler`.

    Falls back to an unrestricted load when ``OP1_UNSAFE_PICKLE=1`` is set, with
    a warning -- an operator who has asked for it should not be blocked, but
    should not be quiet about it either.
    """
    if _unsafe_enabled():
        warnings.warn(
            "OP1_UNSAFE_PICKLE is set: loading a checkpoint with the unrestricted "
            "pickle loader. Only do this for artifacts whose source you trust.",
            UserWarning,
            stacklevel=2,
        )
        logger.warning("Unrestricted pickle load permitted by OP1_UNSAFE_PICKLE")
        # None = no unpickler class, i.e. the plain loader.
        return _open_and_load(source, None)

    return _open_and_load(source, RestrictedUnpickler)


def load_trusted(source: BinaryIO | Path | str) -> Any:
    """Load *source* with the plain pickler. Warns every time.

    This exists so the escape hatch is explicit and greppable rather than an
    environment variable someone forgot was set.
    """
    warnings.warn(
        "load_trusted() uses the unrestricted pickle loader, which may execute "
        "arbitrary code. Only use it for artifacts whose contents you reviewed.",
        UserWarning,
        stacklevel=2,
    )
    return _open_and_load(source, None)


def _open_and_load(
    source: BinaryIO | Path | str,
    unpickler_cls: type[pickle.Unpickler] | None,
) -> Any:
    # A file object is used as given; anything else is treated as a path.
    if hasattr(source, "read"):
        if unpickler_cls is None:
            return pickle.load(source)
        return unpickler_cls(source).load()

    path = Path(source)
    with open(path, "rb") as handle:
        if unpickler_cls is None:
            return pickle.load(handle)
        return unpickler_cls(handle).load()
