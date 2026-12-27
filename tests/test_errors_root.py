"""One error root, no duplicate names — the arrangement Qlib has and we did not (D6).

Measured before this existed
----------------------------
`operator1/` defined **19 distinct error classes across 21 definitions**, all subclassing bare
`Exception`, and two names were defined **twice with different signatures**:

* `VerificationError` — `types.py` takes `(source, detail)`; `steps/verify_identifiers.py`
  takes nothing. `except VerificationError` caught different things depending on import order.
* `MissingArtifactError` — defined in both `monitoring/analysis_record.py` and
  `report/run_manifest.py`.

Qlib's arrangement (`qlib/utils/exceptions.py`) is one root plus named children. This test is
the arrangement made checkable, in both directions:

* a package error that does **not** descend from `Operator1Error` fails (it is invisible to a
  caller who catches the package's own failures);
* a class **name** defined in two modules fails (the F05 duplicate-registry class).
"""

from __future__ import annotations

import ast
import pathlib

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_PKG = _REPO_ROOT / "operator1"

#: Builtin errors the package legitimately uses as a base *in addition to* the root. Each needs
#: a reason: "it is a builtin" is not one, because a builtin base is what makes a caller's
#: `except FileNotFoundError` catch our error — intentional here, accidental elsewhere.
_ALLOWED_BUILTIN_BASES: dict[str, str] = {
    # Qlib parity: callers written against Qlib's contract catch FileNotFoundError.
    "MissingArtifactError": "FileNotFoundError",
    # A restricted unpickler must be catchable as the pickle error it replaces.
    "RestrictedUnpicklingError": "pickle.UnpicklingError",
    # LeakageError historically subclassed ValueError so existing `except ValueError` guards
    # kept working; it now also descends from the root (see its definition).
    "LeakageError": "ValueError",
    # Config parsing errors are value errors at heart and are caught as such in tests.
    "DuplicateKeyError": "ValueError",
}


def _error_classes() -> dict[str, list[tuple[str, int, list[str]]]]:
    """``{class_name: [(relpath, lineno, base_names), ...]}`` for every error class."""
    found: dict[str, list[tuple[str, int, list[str]]]] = {}
    for p in _PKG.rglob("*.py"):
        if "__pycache__" in p.parts:
            continue
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        # INTENTIONAL:  repo-wide scan for exception roots: unparseable files are skipped, not
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = [ast.unparse(b) for b in node.bases]
            # An error class: the name says so, or it descends from one that does. A
            # @dataclass is EXCLUDED: `models/walk_forward.py::ModelDayError` is a per-day
            # error *record*, not an exception, and an earlier version of this test flagged it
            # as an orphan. Name shape alone is not evidence of being an exception.
            is_dataclass = any("dataclass" in ast.unparse(d) for d in node.decorator_list)
            looks_like_error = not is_dataclass and (
                node.name.endswith(("Error", "Exception"))
                or any(b.endswith(("Error", "Exception")) for b in bases)
            )
            if not looks_like_error:
                continue
            rel = str(p.relative_to(_REPO_ROOT))
            found.setdefault(node.name, []).append((rel, node.lineno, bases))
    return found


def test_no_error_class_name_is_defined_twice() -> None:
    """Two classes with one name is the duplicate-registry defect, in the error layer.

    Falsified when a new duplicate appears. It cannot be satisfied by renaming one of them
    without also updating its importers, which is the point.
    """
    dupes = {name: defs for name, defs in _error_classes().items() if len({d[0] for d in defs}) > 1}
    assert not dupes, (
        "the same error class name is defined in more than one module:\n"
        + "\n".join(
            f"  {name}: " + ", ".join(f"{rel}:{ln}" for rel, ln, _ in defs)
            for name, defs in sorted(dupes.items())
        )
        + "\nImport one and alias the other, or give them distinct names."
    )


def test_every_package_error_descends_from_the_root() -> None:
    """A package error outside the root is invisible to `except Operator1Error`.

    That is what forces per-call-site `except Exception` handling, which is how the repo
    acquired 68 broad silent swallows. An error that cannot be caught by family is an error
    that will be caught by everything.
    """
    root = (_REPO_ROOT / "operator1" / "errors.py").read_text(encoding="utf-8")
    assert "class Operator1Error(Exception):" in root, "the root itself was renamed or removed"

    # Root-family names, INCLUDING classes defined outside errors.py that inherit from it.
    family = {
        "Operator1Error",
        "StepError",
        "ClientError",
        "DataError",
        "ConfigError",
        "LeakageRoot",
        # defined in models/segment_plan.py, inherits LeakageRoot -> transitively a root member
        "LeakageError",
    }

    all_classes = _error_classes()
    orphans = []
    for name, defs in all_classes.items():
        if name in family:
            continue
        rel, ln, bases = defs[0]
        # Transitive descent: follow the base chain through the collected table, so
        # `LookAheadBatchError(LookAheadError)` counts once `LookAheadError` is re-parented on
        # to the root. A direct-base check reported it as an orphan -- one of two false
        # positives this test produced before it was corrected.
        seen: set[str] = set()
        stack = [b.split(".")[-1] for b in bases]
        descends = False
        while stack and not descends:
            base = stack.pop()
            if base in seen:
                continue
            seen.add(base)
            if base in family:
                descends = True
                break
            for sibling, sibling_defs in all_classes.items():
                if sibling == base:
                    stack.extend(b.split(".")[-1] for _r, _l, bs in sibling_defs for b in bs)
        if not descends:
            # allow a documented builtin base, but ONLY with a reason recorded
            builtin_ok = any(
                b.split(".")[-1] in _ALLOWED_BUILTIN_BASES.get(name, "") for b in bases
            )
            if not builtin_ok:
                orphans.append(f"{rel}:{ln} {name}({', '.join(bases)})")

    assert not orphans, (
        "these error classes do not descend from Operator1Error:\n"
        + "\n".join(f"  {o}" for o in sorted(orphans))
        + "\nRe-parent onto ClientError/DataError/ConfigError/StepError, or record a builtin "
        "base in _ALLOWED_BUILTIN_BASES with the reason it must stay catchable as that builtin."
    )


def test_the_root_groups_by_subsystem_attribute() -> None:
    """`subsystem` must be a class attribute, so a monitor groups failures without parsing text.

    String-matching for structure is the defect R13/R14 recorded in the report validator.
    """
    from operator1 import errors

    assert errors.Operator1Error.subsystem == "core"
    for cls, expected in (
        (errors.StepError, "step"),
        (errors.ClientError, "client"),
        (errors.DataError, "data"),
        (errors.ConfigError, "config"),
        (errors.LeakageRoot, "leakage"),
    ):
        assert issubclass(cls, errors.Operator1Error), f"{cls.__name__} left the root family"
        assert cls.subsystem == expected, f"{cls.__name__}.subsystem is {cls.subsystem!r}"
        # and it is a CLASS attribute, so it is readable without an instance
        assert "subsystem" in vars(cls)


def test_catching_the_root_catches_the_family() -> None:
    """The arrangement's whole purpose: one `except` for the package's own failures.

    Falsified if a family member stops inheriting, which is how this rots.
    """
    from operator1 import errors

    for cls in (errors.StepError, errors.ClientError, errors.DataError, errors.ConfigError):
        try:
            raise cls("probe")
        except errors.Operator1Error as caught:
            assert caught.subsystem in {"step", "client", "data", "config"}
        # No `else:` here -- vulture reported it "unreachable 'else' block (100%)" and it was
        # right: `raise cls("probe")` ALWAYS raises, so a try/except/else can never reach the
        # else. A family member that stopped inheriting would bypass the `except` clause and
        # propagate out of the test, failing it loudly anyway -- which is the falsification
        # this test exists for, so the dead branch added nothing. Ledger R117.
