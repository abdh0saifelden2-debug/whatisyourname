"""One place that reaches the optional Rust extension (ledger R230).

The file-for-file Rust mirror (`rust/op1_core`, built with maturin) is an OPTIONAL
accelerator: every converted function keeps its pure-Python body, and the extension is
used only when it is importable. R218-R226 wired twelve call sites and each one repeated
the same four lines::

    try:
        import op1_core
        return op1_core.safe_float(val, decimals=decimals)
    except ImportError:
        pass

Twelve copies of one rule is the class this ledger has recorded four times already
(half-life x4, annualisation x2, JSON cache x27, `_safe_float` x5, R227's duplicate
helper) — and the copies had already started to drift: `economic_planes` sets a
`_rust_ok` flag, `profile_schema` returns `None`, `stages/runner` unpacks a tuple first.
The drift that matters is subtler than formatting: an `except ImportError: pass` whose
call sits INSIDE the try also swallows an `ImportError` raised by the call itself, so a
broken port would silently degrade to the Python fallback and look like "extension not
installed". That is the silent-degradation pattern the rest of this engagement removed.

So the probe lands here and the call sites keep only their own logic.
"""

from __future__ import annotations

from typing import Any


def rust_extension() -> Any | None:
    """Return the ``op1_core`` module, or ``None`` when the extension is not installed.

    Re-imported on each call on purpose: ``import`` of an already-loaded module is a
    ``sys.modules`` lookup, and the tests simulate a missing extension by putting
    ``None`` in ``sys.modules["op1_core"]`` at run time (see
    ``tests/test_report_producer_handoff.py``). A module-level import would freeze the
    answer at first-import time and make those fallback tests unexpressible.
    """
    try:
        import op1_core
    except ImportError:
        # INTENTIONAL: the extension is optional by design. Its absence is not an error
        # -- every caller has a pure-Python body kept behaviourally identical to the Rust
        # one (pinned by the parity tests), and the fallback is the documented path.
        return None
    return op1_core
