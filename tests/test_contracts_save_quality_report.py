"""R304: sixty-ninth contract -- `data_quality.save_quality_report`.

The docstring: "Persist quality reports to `cache/data_quality_report.json`.
reports: Output of `run_full_quality_audit()`. output_path: Override output file path.
Returns: str -- Path to the written JSON file."

Measured and pinned:

* it writes a **JSON object keyed by entity**, each value `report.to_dict()`;
* **it RETURNS the path it wrote** (the `output_path` given, or the default when none);
* `output_path` overrides the default and its **parent directory is created**;
* the file parses as JSON and carries one key per report.

The discriminating case is the return value: a body that wrote the file and returned None
(or a constant) passes "a file exists" and breaks the caller that uses the returned path.
"""

from __future__ import annotations

import json
import pathlib

import pandas as pd

from operator1.contracts import Contract, checked
from operator1.quality.data_quality import (
    QualityReport,
    run_full_quality_audit,
    save_quality_report,
)


def _reports() -> dict[str, QualityReport]:
    t = pd.DataFrame({"revenue": [1.0]}, index=pd.to_datetime(["2024-01-02"]))
    return run_full_quality_audit(t, linked_daily={"JP1": t})


def _ensures_save(args, kwargs, result) -> bool:
    reports = args[0] if args else kwargs.get("reports")
    output_path = kwargs.get("output_path", args[1] if len(args) > 1 else None)
    if not isinstance(result, str):
        return False
    # the returned path is the one written (or the default when none was given)
    if output_path is not None and result != str(output_path):
        return False
    p = pathlib.Path(result)
    if not p.exists():
        return False
    # the file parses and carries exactly the report entities
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return False
    # the entity keys must be the report's (when the reports arg is reachable; a
    # wrapper over a zero-arg closure passes none)
    return set(data) == set(reports) if reports else bool(data)


SAVE_CONTRACT = Contract(
    name="save_quality_report",
    requires=None,
    ensures=_ensures_save,
    cases=(),
)


def test_the_save_contract_holds(tmp_path):
    p = tmp_path / "r.json"
    got = save_quality_report(_reports(), str(p))
    assert SAVE_CONTRACT.ensures((_reports(),), {"output_path": str(p)}, got)


def test_it_returns_the_path_it_wrote(tmp_path):
    p = tmp_path / "out.json"
    got = save_quality_report(_reports(), str(p))
    assert got == str(p), "the return value is not the path that was written"
    assert p.exists()


def test_the_file_is_json_keyed_by_entity(tmp_path):
    p = tmp_path / "out.json"
    save_quality_report(_reports(), str(p))
    data = json.loads(p.read_text(encoding="utf-8"))
    assert set(data) == {"target", "JP1"}, set(data)
    assert all(isinstance(v, dict) for v in data.values())


def test_the_parent_directory_is_created(tmp_path):
    p = tmp_path / "nested" / "deeper" / "out.json"
    got = save_quality_report(_reports(), str(p))
    assert got == str(p)
    assert p.exists(), "the parent directory was not created"


def test_the_contract_refuses_two_broken_bodies(tmp_path):
    def returns_none(reports, output_path=None):
        """Writes the file and returns None: the caller's path is lost."""
        p = pathlib.Path(output_path or (tmp_path / "x.json"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({k: r.to_dict() for k, r in reports.items()}), encoding="utf-8")
        return None

    def returns_a_different_path(reports, output_path=None):
        """Returns a path it did NOT write."""
        return str(tmp_path / "not_written.json")

    for broken in (returns_none, returns_a_different_path):
        try:
            got = broken(_reports(), str(tmp_path / "y.json"))
        except Exception:
            # INTENTIONAL: a broken body raising is a refusal; skip to the next.
            continue
        assert (
            SAVE_CONTRACT.ensures((_reports(),), {"output_path": str(tmp_path / "y.json")}, got)
            is False
        ), f"the clause accepted a broken body: {broken.__name__}"


def test_the_wrapper_enforces_the_clause(tmp_path):
    p = tmp_path / "w.json"

    def save() -> str:
        return save_quality_report(_reports(), str(p))

    wrapped = checked(save, SAVE_CONTRACT)
    assert wrapped() == str(p)
    assert getattr(wrapped, "__wrapped__", None) is save
