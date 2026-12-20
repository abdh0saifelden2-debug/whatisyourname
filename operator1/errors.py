"""One error root for the whole package — the arrangement Qlib uses.

Why this exists
---------------
Measured before writing it: the package defined **19 distinct error classes across 21
definitions**, every one of them subclassing bare ``Exception``. Two names were defined
**twice**:

* ``VerificationError`` — `operator1/types.py:48` (takes ``source, detail``) and
  `operator1/steps/verify_identifiers.py:20` (takes nothing). Same name, two incompatible
  signatures, so ``except VerificationError`` catches different things depending on which
  module the importer happened to load.
* ``MissingArtifactError`` — `operator1/monitoring/analysis_record.py:41` and
  `operator1/report/run_manifest.py:150`.

That is the F05 defect class (duplicate registries) in the error layer, and it has the same
consequence Qlib avoided: with no root, a caller cannot catch "an error from this package"
without also catching ordinary ``Exception``, so failure handling gets written per call site —
which is how the repo acquired 68 broad ``except ...: pass`` sites.

Qlib's arrangement (`qlib/utils/exceptions.py`, read at source) is exactly this and nothing
more::

    class QlibException(Exception):
        pass

    class RecorderInitializationError(QlibException): ...
    class LoadObjectError(QlibException): ...
    class ExpAlreadyExistError(Exception): ...

The idea taken is the **root plus subsystem grouping**, not the specific classes.

Design notes
------------
``subsystem`` is a class attribute rather than parsed from the message: a monitor can group
failures without string-matching, which is the mistake the report validator made (R13/R14 —
substring checks standing in for structure).
"""

from __future__ import annotations

__all__ = [
    "ClientError",
    "ConfigError",
    "DataError",
    "Operator1Error",
    "StepError",
]


class Operator1Error(Exception):
    """Root of every error this package defines.

    Catching this catches the package's own failures and nothing else. It deliberately does
    **not** subclass any builtin error: ``MissingArtifactError`` keeps ``FileNotFoundError``
    as its parent (Qlib parity, and callers rely on it), so it is re-parented onto *this*
    root **and** keeps its builtin base via explicit multiple inheritance at its definition
    site rather than being restructured here.
    """

    #: Coarse grouping for monitors and for `except` clauses that want one subsystem.
    #: A class attribute, not a parsed message: string-matching for structure is the defect
    #: R13/R14 recorded.
    subsystem: str = "core"


class StepError(Operator1Error):
    """A pipeline *step* failed — the unit the spine runs and the monitor reports on."""

    subsystem = "step"


class ClientError(Operator1Error):
    """A data-client failure (filings, prices, market APIs).

    The 14 per-market classes (``USEdgarError``, ``KRDartError``, ...) re-parent onto this so
    the whole client layer can be caught, logged and counted as one subsystem.
    """

    subsystem = "client"


class DataError(Operator1Error):
    """Malformed, missing, or unusable data — as distinct from a client that could not fetch."""

    subsystem = "data"


class ConfigError(Operator1Error):
    """A configuration value is missing, unreadable, or contradictory."""

    subsystem = "config"


# `LeakageError` is deliberately NOT defined in this module. `operator1/models/segment_plan.py`
# defines the one the pipeline raises, `backtest_runner` catches and the tests import, and it
# is re-parented onto a root class declared here. Defining a second copy here (my first attempt)
# would have repeated the exact duplicate-name defect this file exists to remove -- the guard
# caught it, which is what the guard is for.
#
# Import order: `segment_plan` imports from this module, so this module must not import from it.


class LeakageRoot(Operator1Error):
    """Root for point-in-time leakage errors.

    Named ``LeakageRoot`` rather than ``LeakageError`` because ``models/segment_plan.py``
    already owns that name (it is what `backtest_runner` catches and the tests import). The
    canonical class there now inherits **both** this root and ``ValueError``, so existing
    `except ValueError` guards keep working while `except Operator1Error` also catches it.

    Leakage is the one error a financial pipeline must never swallow, so it must be catchable
    by family and by its historical builtin -- that is why the two bases are deliberate here
    and recorded in `tests/test_errors_root.py`.
    """

    subsystem = "leakage"
