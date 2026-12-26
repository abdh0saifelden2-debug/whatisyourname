"""Analysis artifacts with a declared contract — Qlib's `RecordTemp`, without the store.

Ported from `microsoft/qlib/workflow/record_temp.py` (`RecordTemp` at :29,
`ACRecordTemp` at :219). The idea taken is the **contract**, not the storage:

* ``list()`` **declares** the artifacts a record produces;
* ``check()`` **enforces** that they exist, raising ``FileNotFoundError`` if not;
* ``depend_cls`` makes ordering a declared fact, so a downstream analysis cannot run
  on a missing upstream artifact and quietly produce a wrong number;
* ``generate()`` orchestrates: verify parents -> run -> save -> (caller verifies).

Why this exists here: the most repeated defect in this repo is *something built,
wired far enough to look used, consumed or verified by nothing*. F09 (the triage
reached a log line), F11 (``SegmentPlan`` with zero consumers), F24 (the Monte Carlo
draws seam had no production caller), ``n_real_obs`` (computed, never consumed).
Declare-then-verify turns that class of defect from invisible into a raised exception.

**Deliberately NOT ported** (recorded in
``plans/o6-o7-analysis-record-and-metrics-registry-plan.md`` PART 0):

* the ``recorder`` abstraction (mlflow-backed artifact store) — we have ``cache/`` and
  JSONL ledgers already, and a second source of truth is a cost, not a feature;
* ``load(parents=True)`` with ``class_casting`` — Qlib's experiment-tracking
  convenience, which would drag that abstraction in with it.

Storage here is a plain directory, so ``save`` writes bytes and ``check`` stats paths.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

logger = logging.getLogger(__name__)


class MissingArtifactError(FileNotFoundError):
    """A declared artifact was not produced.

    Subclasses ``FileNotFoundError`` so a caller written against Qlib's contract
    (which raises exactly that) keeps working, while the name says what actually
    went wrong: the record promised this output and did not deliver it.
    """


@dataclass
class AnalysisRecord:
    """Base class: an analysis step whose outputs are declared and verified.

    Subclasses set ``artifact_path`` (a subdirectory name), optionally
    ``depend_cls``, implement ``list()`` to declare their artifacts, and
    ``_generate()`` to produce them.

    Example
    -------
    >>> class MyRecord(AnalysisRecord):
    ...     artifact_path = "my_analysis"
    ...     def list(self):
    ...         return ["result.json"]
    ...     def _generate(self, **kw):
    ...         self.write_json("result.json", {"ok": True})
    ...         return {"result.json": Path("result.json")}
    """

    #: Subdirectory under the root, mirroring Qlib's `artifact_path`.
    #:
    #: ``ClassVar`` is essential, not stylistic: as a plain dataclass field its default
    #: (None) becomes an *instance* attribute that shadows the subclass's
    #: ``artifact_path = "good"``. Measured before this fix: `type(p).artifact_path` was
    #: `"good"` while `p.artifact_path` was `None`, so every record wrote to the root and
    #: a child's parent-check looked in the wrong directory and passed. A declaration
    #: must live on the class, which is exactly how Qlib treats it.
    artifact_path: ClassVar[str | None] = None
    #: Record class that must have complete artifacts before this one generates.
    depend_cls: ClassVar[type[AnalysisRecord] | None] = None
    #: Directory everything is written under. Set by the caller/constructor.
    root: Path = field(default_factory=lambda: Path("."))
    #: Skip regeneration when the artifacts are already complete (Qlib's flag).
    skip_existing: bool = False

    # -- path helpers (Qlib's get_path) -----------------------------------

    def directory(self) -> Path:
        """Absolute directory for this record's artifacts."""
        if self.artifact_path:
            return Path(self.root) / self.artifact_path
        return Path(self.root)

    def get_path(self, name: str | None = None) -> Path:
        """Path to one artifact (or the directory when ``name`` is None)."""
        base = self.directory()
        return base / name if name else base

    # -- the contract ------------------------------------------------------

    def list(self) -> list[str]:
        """Declare the artifacts this record produces. Subclasses override."""
        return []

    def check(self, *, include_self: bool = False, parents: bool = True) -> None:
        """Verify declared artifacts exist; raise ``MissingArtifactError`` if not.

        Mirrors Qlib's ``check(include_self, parents)``: ``parents`` walks
        ``depend_cls`` first (so a missing upstream artifact is reported as such),
        ``include_self`` verifies this record's own declarations.

        Raises
        ------
        MissingArtifactError
            Naming the specific missing path, rather than a bare
            ``FileNotFoundError`` with no context.
        """
        if parents and self.depend_cls is not None:
            parent = self.depend_cls(root=self.root)
            # Parents are checked including their own artifacts: a parent that
            # declares outputs but has none is exactly the silent-gap case.
            parent.check(include_self=True, parents=True)
        if include_self:
            missing = [name for name in self.list() if not self.get_path(name).exists()]
            if missing:
                raise MissingArtifactError(
                    f"{type(self).__name__} declares {len(self.list())} artifact(s) but "
                    f"{len(missing)} are missing under {self.directory()}: {missing}"
                )

    def save(self, artifacts: dict[str, Any] | None = None) -> None:
        """Persist already-built artifacts (Qlib's ``save``).

        Accepts ``{name: path}`` for files written in place, ``{name: bytes|str}`` for
        content to write, and ``{name: obj}`` for JSON-serialisable objects. Kept
        small and explicit: the point of the contract is that ``list()`` and reality
        agree, not that saving is magic.
        """
        if not artifacts:
            return
        self.directory().mkdir(parents=True, exist_ok=True)
        for name, value in artifacts.items():
            target = self.get_path(name)
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(value, Path):
                # Already written in place by the subclass; nothing to copy.
                if not value.exists():
                    raise MissingArtifactError(
                        f"{type(self).__name__} returned {name!r} as {value}, which "
                        f"does not exist -- the record claimed an artifact it did not write"
                    )
                continue
            if isinstance(value, bytes):
                target.write_bytes(value)
            elif isinstance(value, str):
                target.write_text(value, encoding="utf-8")
            else:
                target.write_text(json.dumps(value, indent=2, default=str), encoding="utf-8")

    def _generate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Produce the artifacts. Subclasses must override."""
        raise NotImplementedError(f"{type(self).__name__} must implement _generate()")

    def generate(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Verify parents, run ``_generate``, save, then verify ourselves.

        Ordering follows Qlib's ``ACRecordTemp.generate`` with one deliberate
        strengthening: **after** saving, ``check(include_self=True)`` runs again, so a
        subclass that declares an artifact and forgets to write it fails here rather
        than at some later read. Qlib relies on the caller to check; for a repo whose
        recurring defect is "produced but never verified", verifying inline is the
        whole point.
        """
        if self.skip_existing and self.list():
            try:
                self.check(include_self=True, parents=False)
            except MissingArtifactError:
                # INTENTIONAL: an incomplete artifact is exactly why this branch regenerates it; the
                # exception IS the signal.
                pass  # incomplete -> regenerate
            else:
                logger.info("%s artifacts already complete; skipping", type(self).__name__)
                return {}

        # Parents must be complete, or the numbers we are about to compute are wrong.
        self.check(include_self=False, parents=True)

        artifacts = self._generate(*args, **kwargs) or {}
        if isinstance(artifacts, dict):
            self.save(artifacts)

        # The strengthening: we promised these outputs, so prove we delivered them.
        self.check(include_self=True, parents=False)
        return artifacts

    # -- convenience for subclasses ---------------------------------------

    def write_text(self, name: str, text: str) -> Path:
        target = self.get_path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def write_json(self, name: str, payload: Any) -> Path:
        target = self.get_path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        return target


#: Type of a "check then act" helper, kept for callers that want to branch on it.
CheckFn = Callable[[], None]
