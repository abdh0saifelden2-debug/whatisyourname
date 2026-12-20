"""Result fields that nothing consumes are a defect, not a curiosity (F15/F09/F24).

What this measures
------------------
Across ~1500 annotated dataclass fields, a field-qualified sweep finds two populations:

* **unreferenced** -- declared but neither written nor read. A field with no writer reads as
  capability that does not exist.
* **write-only** -- written but never read. The F08 "computed then dropped" class: the code
  pays to compute a value (sometimes an expensive fit) and nothing consumes it. Clearest
  instance: ``RegimeDistribution.evt_*`` -- ``genpareto.fit()`` runs for every regime and the
  result is discarded.

``AdaptiveModelParams`` frames it: its docstring said the fields let modules "use this as a
drop-in replacement" for their own constants, and measurement showed the consumers kept their
hardcoded values -- byte-equal to the dead defaults, so nothing ever moved.

Why a generated baseline and not a literal
------------------------------------------
The baseline lives in ``dead_dataclass_fields_baseline.json`` beside this file and is produced
by the **same kernel that checks it**, so the two cannot disagree. While this test was being
written the set was maintained by hand three times and the hand-maintained literal drifted
every time (a splice dropped entries; a different kernel gave 148 vs 155). A generated
baseline cannot have that failure.

Regenerating is deliberate:
``ALPHACODE_UPDATE_DEAD_FIELD_BASELINE=1 pytest tests/test_dead_dataclass_fields.py``

Why pin rather than fix
-----------------------
Making a write-only field live changes model inputs (sampling Monte-Carlo tails from the
fitted GPD; sizing positions from ``cdar_95``). Standing rules 6-8 require research, an
explicit donor comparison, a listing and a plan before a model changes, so the defect is
recorded and the fix is left to a plan.

How my earlier attempts got this wrong (kept, because the method is the lesson)
------------------------------------------------------------------------------
1. Counting only attribute loads missed **constructor keyword arguments**:
   ``GraphRiskResult(overall_hhi=o_hhi)`` is a read; the first sweep called the field dead.
2. Matching any string literal made test-function names count --
   ``test_apple_not_in_survival_most_days`` contains ``in_survival``, so the field looked live.
3. A global name match cannot distinguish a dataclass field from an unrelated **function
   parameter** of the same name: ``lower_bound`` is both ``FusedPrediction.lower_bound`` and a
   parameter of ``_validate_interval``. Hence: only names unique to one dataclass are judged
   by name.
"""

from __future__ import annotations

import ast
import json
import os
import pathlib

import pytest

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
_THIS_FILE = pathlib.Path(__file__).resolve()
_BASELINE_PATH = pathlib.Path(__file__).with_name("dead_dataclass_fields_baseline.json")
_WRITE_ONLY_KEY = "write_only_count"


_TESTS_DIR = _REPO_ROOT / "tests"


def _py_files(*, include_tests: bool = True) -> list[pathlib.Path]:
    """Python files to scan; `tests/` optionally EXCLUDED.

    Excluding this file is load-bearing: a hand-written map here would make every recorded
    name look "used" through its own string literals.

    Excluding `tests/` is load-bearing for the SAME reason, and its absence was a real hole
    (ledger R87, 2026-12-17). The write-only check originally scanned tests too, so a test that
    merely asserts `result.some_field is not None` counted as that field's production reader.
    Adding a regression test therefore REMOVED its subject from the dead-field baseline and made
    the guard report the field as consumed when no production code reads it. Measured on
    `SmoothingResult.beneish_m5_score` / `.beneish_m5_m8_agreement`: both left the baseline on the
    strength of `tests/test_beneish_m5.py` alone, while the only production reader in the package
    is `beneish_m5_probability` (a different field).
    """
    return [
        p
        for p in _REPO_ROOT.rglob("*.py")
        if not any(s in p.parts for s in (".git", ".venv", "cache", "__pycache__"))
        and p.resolve() != _THIS_FILE
        and (include_tests or _TESTS_DIR not in p.parents)
    ]


def _declared() -> dict[tuple[str, str, str], int]:
    """Annotated dataclass fields as ``(relpath, class, field) -> line``."""
    out: dict[tuple[str, str, str], int] = {}
    for p in _py_files():
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        # INTENTIONAL:  repo-wide scan of dataclass fields: unreadable/unparseable files are
        # missing or malformed baseline simply yields no entries.
        except (OSError, SyntaxError):
            continue
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            if not any("dataclass" in ast.unparse(d) for d in cls.decorator_list):
                continue
            for st in cls.body:
                if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name):
                    out[(str(p.relative_to(_REPO_ROOT)), cls.name, st.target.id)] = st.lineno
    return out


def _reading_evidence() -> tuple[set[str], set[str]]:
    """(names read by attribute load or keyword arg, names written by attribute store)."""
    read: set[str] = set()
    written: set[str] = set()
    # PRODUCTION readers only -- see the `include_tests` note in `_py_files`. A test asserting
    # `field is not None` proves the field EXISTS, not that any consumer uses it. Without this,
    # adding a regression test silently DELETED its subject from the dead-field baseline.
    for p in _py_files(include_tests=False):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        # INTENTIONAL:  repo-wide scan of dataclass fields: unreadable/unparseable files are
        # missing or malformed baseline simply yields no entries.
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                if isinstance(node.ctx, ast.Load):
                    read.add(node.attr)
                elif isinstance(node.ctx, ast.Store):
                    written.add(node.attr)
            elif isinstance(node, ast.keyword) and node.arg:
                read.add(node.arg)
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                # STRING KEYS ARE READS (R38). Result dataclasses reach consumers through
                # `asdict()` into a dict, and a dict field is read as `adv.get("moat")` or
                # `adv["moat"]` -- a string subscript, NOT an attribute load. Without this the
                # guard over-reported: it listed `capital_cycle`, `garch_vol_term_structure`,
                # `implied_cost_of_capital` and 5 more as write-only when the report renders
                # every one of them, and it could not see a reader added for any dict field.
                #
                # Counting every string constant is deliberately permissive: it can only make a
                # field look READ (reducing false "dead field" reports), never write-only. The
                # failure mode this file exists to catch -- a field nothing consumes -- is still
                # caught, because a genuinely dead field's name appears in no string anywhere.
                read.add(node.value)
    return read, written


def _compute() -> dict[str, object]:
    """The current measurement. This is the single kernel; the baseline comes from it."""
    declared = _declared()
    by_name: dict[str, list[tuple[str, str, str]]] = {}
    for key in declared:
        by_name.setdefault(key[2], []).append(key)
    # only names unique to one dataclass can be judged by name (see module docstring, point 3)
    unique: dict[str, tuple[str, str, str]] = {
        n: ks[0] for n, ks in by_name.items() if len(ks) == 1
    }

    read, written = _reading_evidence()
    unreferenced: list[str] = []
    write_only: list[str] = []
    for name, (f, c, n) in unique.items():
        entry = f"{f}|{c}|{n}"
        if name not in read and name not in written:
            unreferenced.append(entry)
        elif name in written and name not in read:
            write_only.append(entry)
    return {
        "unreferenced": sorted(unreferenced),
        "write_only": sorted(write_only),
        _WRITE_ONLY_KEY: len(write_only),
    }


def _baseline() -> dict[str, object]:
    """Load the generated baseline, creating it once if absent."""
    if not _BASELINE_PATH.exists():
        data = _compute()
        _BASELINE_PATH.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        return data
    return json.loads(_BASELINE_PATH.read_text(encoding="utf-8"))


def test_no_dataclass_field_is_unreferenced() -> None:
    """The unreferenced set must equal the generated baseline, in both directions.

    Falsified when a NEW field nothing references appears (the change must be deliberate) and
    when a recorded field becomes referenced (the entry is stale and must go).
    """
    current = _compute()
    if os.environ.get("ALPHACODE_UPDATE_DEAD_FIELD_BASELINE") == "1":
        _BASELINE_PATH.write_text(
            json.dumps(current, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        pytest.skip("baseline regenerated; this run only writes the file, not a workspace limit")

    cur = set(current["unreferenced"])  # type: ignore[arg-type]
    base = set(_baseline()["unreferenced"])  # type: ignore[arg-type]

    grew = sorted(cur - base)
    assert not grew, (
        f"{len(grew)} dataclass field(s) are referenced NOWHERE and are new:\n"
        + "\n".join(f"  {e}" for e in grew)
        + "\nEither use the field, or regenerate the baseline on purpose: "
        "ALPHACODE_UPDATE_DEAD_FIELD_BASELINE=1 pytest tests/test_dead_dataclass_fields.py"
    )

    shrank = sorted(base - cur)
    assert not shrank, (
        f"{len(shrank)} field(s) recorded as unreferenced are now used:\n"
        + "\n".join(f"  {e}" for e in shrank)
        + "\nGood news -- regenerate the baseline so the map stays true."
    )


def test_write_only_field_count_matches_the_baseline() -> None:
    """The F08 population is pinned, measured by the same kernel as the baseline."""
    current = _compute()
    base = _baseline()
    now, then = current[_WRITE_ONLY_KEY], base[_WRITE_ONLY_KEY]
    assert now == then, (
        f"write-only dataclass fields is now {now}, baseline {then}. Investigate before "
        "regenerating: this is the F08 'computed then dropped' class, where a computed value "
        "has no consumer.\n"
        f"Current sample: {current['write_only'][:8]}"
    )


def test_the_shared_name_blind_spot_is_pinned_and_acknowledged() -> None:
    """The kernel's own limitation, measured, so it cannot grow silently.

    `_compute` judges a field only when its name is unique to one dataclass (module docstring,
    point 3): a shared name cannot be attributed to a class by a name-based sweep. That is a real
    blind spot -- during R12 I added a `catalyst_tier_weights` field whose only load was a log
    line in the same function (write-only, the F08 class this file exists to catch) and the guard
    could NOT see it, because the name was also declared on `ThesisScorecard`.

    A field-qualified kernel would close it; that is a rewrite, not a patch, and a name-based
    approximation would produce the false positives this file's history is full of. So the hole
    is pinned here instead: the count must not grow without someone deciding to.
    """
    by_name: dict[str, list[str]] = {}
    for _f, cls, name in _declared():
        by_name.setdefault(name, []).append(cls)

    shared = {n: sorted(cls) for n, cls in by_name.items() if len(cls) > 1}
    assert len(shared) <= 121, (
        f"shared dataclass field names grew to {len(shared)} (was 121).\n"
        # 119 -> 121 on 2026-12-17, reason stated as this guard requires: the spine work
        # added real monitoring types whose field names are shared with existing ones --
        # `StepRecord`+`HealthReport` share `degraded`, `StepRun`+`WrapperProbeResult`
        # share `steps`, and `ArtifactRecord`+`Finding` share `path`/`kind`. These are
        # genuine new-API names, not a blind bump: verified by recomputing the count with
        # the four new classes excluded, which returns the old 117 -- i.e. the growth is
        # exactly the new types and nothing else.
        "A newly-shared name makes that field invisible to the write-only check above -- the "
        "exact hole that hid a write-only field during R12. If the growth is intended, bump "
        "this bound and say why here."
    )
    # The R12 fields are now UNIQUE to `ThesisScorecard`, which is precisely why the write-only
    # check can see them: removing the second declaration (a write-only field on `FusionResult`)
    # restored uniqueness. Asserted as the positive consequence, not the historical one.
    both = {"catalyst_regime", "catalyst_tier_weights"}
    assert not (both & set(shared)), (
        "the R12 catalyst fields became shared again; they would drop out of the write-only "
        "check, which is the hole this test exists to keep visible"
    )


def test_the_baseline_names_only_real_fields() -> None:
    """Baseline entries must name fields that exist, so it cannot drift from the code."""
    declared = _declared()
    existing = {f"{f}|{c}|{n}" for f, c, n in declared}
    assert len(existing) > 1000, f"only {len(existing)} dataclass fields found; parser broken?"
    missing = [e for e in _baseline()["unreferenced"] if e not in existing]  # type: ignore[union-attr]
    assert not missing, (
        "baseline entries name fields that do not exist (renamed class or field?):\n"
        + "\n".join(f"  {e}" for e in missing)
    )
