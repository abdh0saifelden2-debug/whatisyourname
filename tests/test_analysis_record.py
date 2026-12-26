"""The declare-then-verify contract, ported from Qlib's `RecordTemp` (O7).

Donor: `microsoft/qlib/workflow/record_temp.py` — `RecordTemp` at :29,
`ACRecordTemp` at :219.

The contract is four lines of idea:

    list()      DECLARES the artifacts a record produces
    check()     ENFORCES that they exist, raising FileNotFoundError
    depend_cls  makes ordering a declared fact
    generate()  verify parents -> run -> save -> verify self

**Why this repo needs it specifically.** The most repeated defect here is *something
built, wired far enough to look used, verified by nothing*: F09 (the survival triage
reached a log line), F11 (`SegmentPlan` with zero consumers), F24 (the Monte Carlo
draws seam had no production caller), `n_real_obs` (computed, never consumed). Each
was invisible because nothing asserted that a declared output existed. Declare-then-
verify turns that class of defect into a raised exception at the point of production.

The `generate()` here is deliberately **stronger** than Qlib's: Qlib leaves the
post-save check to the caller; ours runs `check(include_self=True)` inline, because
"produced but never verified" is exactly the defect being designed out.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operator1.monitoring.analysis_record import (
    AnalysisRecord,
    MissingArtifactError,
)


class _Good(AnalysisRecord):
    artifact_path = "good"

    def list(self) -> list[str]:
        return ["a.json", "b.txt"]

    def _generate(self, **kw):
        return {
            "a.json": self.write_json("a.json", {"ok": True}),
            "b.txt": self.write_text("b.txt", "hello"),
        }


class _DeclaresButForgets(AnalysisRecord):
    """Declares two artifacts, writes one. The defect this contract exists for."""

    artifact_path = "forgetful"

    def list(self) -> list[str]:
        return ["present.txt", "absent.txt"]

    def _generate(self, **kw):
        return {"present.txt": self.write_text("present.txt", "here")}


class _NeedsParent(AnalysisRecord):
    artifact_path = "child"
    depend_cls = _Good

    def list(self) -> list[str]:
        return ["child.json"]

    def _generate(self, **kw):
        return {"child.json": self.write_json("child.json", {"child": 1})}


# ---------------------------------------------------------------------------
# The core promise: declared but not produced must RAISE
# ---------------------------------------------------------------------------


def test_declared_but_unproduced_artifact_raises(tmp_path: Path) -> None:
    """The whole point. Without this, "declared" is decoration.

    A record that promises `absent.txt` and does not write it must fail loudly at the
    point of generation, not silently leave a gap that a later reader trusts.
    """
    record = _DeclaresButForgets(root=tmp_path)
    with pytest.raises(MissingArtifactError, match=r"absent\.txt"):
        record.generate()


def test_missing_artifact_error_is_a_filenotfounderror() -> None:
    """Callers written against Qlib's contract still work: it raises FileNotFoundError."""
    assert issubclass(MissingArtifactError, FileNotFoundError)


def test_a_complete_record_passes(tmp_path: Path) -> None:
    """The positive case, so the gate is not just always-failing."""
    record = _Good(root=tmp_path)
    artifacts = record.generate()
    assert set(artifacts) == {"a.json", "b.txt"}
    assert (tmp_path / "good" / "a.json").exists()
    assert (tmp_path / "good" / "b.txt").read_text(encoding="utf-8") == "hello"
    # And the gate confirms it independently.
    record.check(include_self=True)


def test_check_names_every_missing_artifact(tmp_path: Path) -> None:
    """The error must be actionable: which artifacts, and where."""
    record = _DeclaresButForgets(root=tmp_path)
    record.write_text("present.txt", "here")  # write only the one it declares as present
    with pytest.raises(MissingArtifactError) as exc:
        record.check(include_self=True)
    message = str(exc.value)
    assert "absent.txt" in message
    assert "present.txt" not in message, "reported a present artifact as missing"


# ---------------------------------------------------------------------------
# depend_cls: ordering as a declared fact
# ---------------------------------------------------------------------------


def test_missing_parent_prevents_generation(tmp_path: Path) -> None:
    """A child must refuse to compute on an absent parent.

    This is Qlib's `except FileNotFoundError: logger.warning(...); return` path, except
    we raise rather than return quietly — a downstream analysis built on a missing
    upstream artifact produces a wrong number, and silence is how that reaches a report.
    """
    child = _NeedsParent(root=tmp_path)
    with pytest.raises(MissingArtifactError):
        child.generate()


def test_child_generates_once_the_parent_exists(tmp_path: Path) -> None:
    """The parent is `_Good`, whose own `artifact_path` is "good".

    My first version constructed the parent as ``_Good(root=tmp_path)``, so its
    artifacts landed in ``tmp_path/good/good/`` while the child (whose root is
    ``tmp_path``) looked in ``tmp_path/good/``. The parent/child root convention is:
    both are constructed with the SAME root, and each contributes its own
    ``artifact_path``. That is Qlib's model too (``get_path`` joins artifact_path to the
    recorder), and the mistake was in the test, not the contract.
    """
    _Good(root=tmp_path).generate()
    child = _NeedsParent(root=tmp_path)
    result = child.generate()
    assert "child.json" in result
    assert (tmp_path / "child" / "child.json").exists()
    assert (tmp_path / "good" / "a.json").exists()


def test_parent_checked_including_its_own_artifacts(tmp_path: Path) -> None:
    """A parent that declares outputs but has none must not satisfy the dependency.

    Checking only for the parent *directory* existing would be the sendable gap: the
    downstream analysis would run on artifacts that were never produced.
    """
    (tmp_path / "good").mkdir(parents=True, exist_ok=True)  # dir exists, artifacts do not
    child = _NeedsParent(root=tmp_path)
    with pytest.raises(MissingArtifactError):
        child.generate()


# ---------------------------------------------------------------------------
# skip_existing semantics (Qlib's flag)
# ---------------------------------------------------------------------------


def test_skip_existing_skips_a_complete_record(tmp_path: Path) -> None:
    record = _Good(root=tmp_path, skip_existing=True)
    record.generate()
    again = record.generate()
    assert again == {}, "a complete record regenerated despite skip_existing"


def test_skip_existing_regenerates_an_incomplete_record(tmp_path: Path) -> None:
    """Qlib's exact semantics: incomplete -> fall through and generate."""
    record = _Good(root=tmp_path, skip_existing=True)
    record.directory().mkdir(parents=True, exist_ok=True)
    (tmp_path / "good" / "a.json").write_text("{}", encoding="utf-8")  # b.txt absent
    artifacts = record.generate()
    assert "b.txt" in artifacts
    record.check(include_self=True)


# ---------------------------------------------------------------------------
# save(): the declared name and the written bytes must agree
# ---------------------------------------------------------------------------


def test_save_rejects_a_path_it_never_wrote(tmp_path: Path) -> None:
    """Returning `{name: Path}` for a file that was not written must fail.

    Otherwise `save` would record a promise and `check` would later find nothing —
    the same gap, one layer down.
    """

    class Liar(AnalysisRecord):
        artifact_path = "liar"

        def list(self):
            return ["imaginary.json"]

        def _generate(self, **kw):
            return {"imaginary.json": self.get_path("imaginary.json")}

    with pytest.raises(MissingArtifactError, match=r"imaginary\.json"):
        Liar(root=tmp_path).generate()


def test_json_artifacts_are_valid_json(tmp_path: Path) -> None:
    _Good(root=tmp_path).generate()
    payload = json.loads((tmp_path / "good" / "a.json").read_text(encoding="utf-8"))
    assert payload == {"ok": True}


def test_a_record_without_a_path_writes_to_the_root(tmp_path: Path) -> None:
    """`artifact_path = None` must mean "right here", not "somewhere else"."""

    class Flat(AnalysisRecord):
        def list(self):
            return ["flat.json"]

        def _generate(self, **kw):
            return {"flat.json": self.write_json("flat.json", {"flat": True})}

    Flat(root=tmp_path).generate()
    assert (tmp_path / "flat.json").exists()
