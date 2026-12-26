"""The run's own `list()` / `check()` — what a completed run actually produced.

Ported from `microsoft/qlib` `workflow/record_temp.py`, where every record declares its outputs
and the *set* of declarations is the record of what ran:

    class RecordTemp:
        artifact_path = None
        depend_cls = None
        def list(self): return []                     # DECLARES the artifacts
        def check(self, include_self=False, parents=True):
            ...raise FileNotFoundError when a declared artifact is absent

At O7 this contract was ported for a single analysis record (`monitoring/analysis_record.py`).
This module applies the same discipline to **a whole pipeline run**, which is the gap the
comparison identified: 27 distinct artifacts are written across three modules and the completion
event carried no inventory at all (`run_done` = `message="exit 0"`).

Two properties matter, and both are deliberate:

* **The manifest is derived by OBSERVING the filesystem after the run, not by tracking writes.**
  A tracked list is a second source of truth and can drift from reality; an observed list cannot.
  Rebuild it and any out-of-band file appears.
* **A declared-but-absent artifact is reported as missing, by name.** That is `check()`'s whole
  purpose, and it is the discipline this repo needed repeatedly (F09, F11, F24, the four masking
  skips): a silent absence and a success look identical.

Qlib also declares each artifact per record rather than in one flat list, so a partial run can
say *where* it stopped. ``STAGE_ARTIFACTS`` keeps that structure.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from operator1.monitoring.analysis_record import MissingArtifactError

logger = logging.getLogger(__name__)


#: Artifacts grouped by the pipeline stage that produces them, in run order. Grouping (rather
#: than one flat list) is Qlib's per-record structure: it lets a partial run report the stage it
#: reached instead of only a count.
#:
#: A stage whose artifacts are all optional should be marked in ``OPTIONAL_STAGES``.
STAGE_ARTIFACTS: dict[str, tuple[str, ...]] = {
    "profile": ("company_profile.json",),
    "report": ("report.html",),
    "tearsheet": ("tearsheet.html",),
    "triage": ("triage_card.md",),
    "dashboard": ("interactive_dashboard.html",),
    "prediction_log": ("prediction_metrics.json", "prediction_metrics.md"),
    "run_log": ("pipeline_run.md",),
    "company_profile_json": ("result.json",),
}

#: Stages whose artifacts may legitimately be absent on a successful run (e.g. a feature that
#: was not enabled). Absence in these is reported but not counted as a failure -- otherwise the
#: manifest would be permanently "failed" for optional outputs, and a permanently-red signal is
#: ignored, which is worse than no signal.
OPTIONAL_STAGES: frozenset[str] = frozenset({"prediction_log", "company_profile_json", "dashboard"})


@dataclass
class ArtifactRecord:
    """One produced file: its declared name, where it is, and what it weighs."""

    name: str
    path: str
    size_bytes: int
    modified: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "path": self.path,
            "size_bytes": self.size_bytes,
            "modified": self.modified,
        }


@dataclass
class RunManifest:
    """What a run produced, and what it declared but did not produce.

    ``missing_required`` is the field that carries the signal: a declared artifact that is
    absent on a non-optional stage. It fails ``check()`` for the same reason Qlib's does -- a
    report generated from absent data is worse than no report.
    """

    root: str
    produced: list[ArtifactRecord] = field(default_factory=list)
    missing: list[dict[str, str]] = field(default_factory=list)
    unknown_files: list[str] = field(default_factory=list)

    #: Step-level health from the pipeline spine, ``{"steps": [...], "counters": {...}}``.
    #:
    #: Measured before adding this: `failed_steps`, `degraded_steps` and the whole
    #: `monitoring.step_monitor` module had **0 references** in `operator1/report/` and
    #: `operator1/stages/`. The spine recorded every step failure and nothing read it -- the
    #: same "declared but unread" defect (F09) the spine exists to prevent, one level up. A run
    #: manifest is where an operator looks to ask "what did this run actually do", so the answer
    #: belongs here rather than in a log file nobody greps.
    step_health: dict[str, Any] = field(default_factory=dict)

    @property
    def missing_required(self) -> list[dict[str, str]]:
        """Missing artifacts on stages that are NOT optional."""
        return [m for m in self.missing if m.get("stage") not in OPTIONAL_STAGES]

    @property
    def missing_optional(self) -> list[dict[str, str]]:
        return [m for m in self.missing if m.get("stage") in OPTIONAL_STAGES]

    def stage_outcomes(self) -> dict[str, str]:
        """Per stage: ``produced`` / ``partial`` / ``missing`` (optional) / ``missing-required``.

        A coarse summary for the run report, computed from the observed files.
        """
        out: dict[str, str] = {}
        for stage, names in STAGE_ARTIFACTS.items():
            found = sum(1 for n in names if any(p.name == n for p in self.produced))
            if found == len(names):
                out[stage] = "produced"
            elif found:
                out[stage] = "partial"
            else:
                out[stage] = "missing" if stage in OPTIONAL_STAGES else "missing-required"
        return out

    @property
    def failed_steps(self) -> list[dict[str, Any]]:
        """Spine records for steps that FAILED (tolerated or not).

        Coarse on purpose: a report should say *which* steps failed and in which subsystem, not
        reproduce the monitor's internals. Empty means every step ran.
        """
        steps = self.step_health.get("steps", []) if self.step_health else []
        return [s for s in steps if isinstance(s, dict) and s.get("ok") is False]

    @property
    def degraded_steps(self) -> list[dict[str, Any]]:
        """Spine records for steps that ran with less than their declared full input."""
        steps = self.step_health.get("steps", []) if self.step_health else []
        return [s for s in steps if isinstance(s, dict) and s.get("degraded")]

    def step_health_summary(self) -> str:
        """One line for the run report: what ran, what failed, what degraded."""
        counters = (self.step_health or {}).get("counters", {})
        if not counters:
            return "step health: not recorded (no monitor was passed to run_steps)"
        return (
            f"step health: {counters.get('steps_run', 0)} ran, "
            f"{counters.get('steps_failed', 0)} failed "
            f"({counters.get('steps_tolerated', 0)} tolerated), "
            f"{counters.get('steps_degraded', 0)} degraded, "
            f"{counters.get('steps_fetched', 0)} fetched"
        )

    def check(self) -> None:
        """Qlib's ``check()``: raise when a DECLARED, non-optional artifact is absent.

        Raises
        ------
        MissingArtifactError
            Naming every missing artifact and the stage that should have produced it.
        """
        if self.missing_required:
            listing = ", ".join(f"{m['name']} ({m['stage']})" for m in self.missing_required)
            raise MissingArtifactError(
                f"run declared {len(self.missing_required)} required artifact(s) that are "
                f"absent under {self.root}: {listing}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root,
            "n_produced": len(self.produced),
            "n_missing": len(self.missing),
            "n_missing_required": len(self.missing_required),
            "produced": [p.to_dict() for p in self.produced],
            "missing": self.missing,
            "missing_required": self.missing_required,
            "stage_outcomes": self.stage_outcomes(),
        }


# `MissingArtifactError` is imported above, from its single canonical definition. This module
# used to define a second, byte-identical class of the same name (the F05 duplicate-registry
# defect in the error layer): two classes with one name are two different `except` targets.


def _scan_dirs(root: Path) -> dict[str, Path]:
    """Every file beneath ``root`` one and two levels deep, by filename.

    Bounded depth on purpose: the pipeline writes artifacts directly into the output directory
    and into a nested ``report/`` subdirectory, and an unbounded walk would drag in the whole
    cache tree (thousands of parquet files) and make the manifest useless.
    """
    found: dict[str, Path] = {}
    if not root.exists():
        return found
    for depth_glob in ("*", "*/*"):
        for p in root.glob(depth_glob):
            if p.is_file():
                # Later (deeper) matches win, so a nested report/ file is not shadowed by a
                # stale top-level copy of the same name.
                found[p.name] = p
    return found


def build_run_manifest(
    root: Path | str,
    *,
    stages: dict[str, tuple[str, ...]] | None = None,
) -> RunManifest:
    """Observe ``root`` and compare it against the declared artifacts.

    Deliberately filesystem-derived: rebuild it after touching the directory and the result
    changes. A write-tracking manifest would be a second source of truth that can silently
    disagree with what is on disk.
    """
    root_path = Path(root)
    declared = stages if stages is not None else STAGE_ARTIFACTS
    present = _scan_dirs(root_path)

    manifest = RunManifest(root=str(root_path))
    declared_names: set[str] = set()

    for stage, names in declared.items():
        for name in names:
            declared_names.add(name)
            path = present.get(name)
            if path is None:
                manifest.missing.append({"stage": stage, "name": name})
                continue
            try:
                stat = path.stat()
                modified = datetime.fromtimestamp(stat.st_mtime, tz=UTC).isoformat()
                size = stat.st_size
            except OSError as exc:  # a file that vanished between scan and stat
                manifest.missing.append({"stage": stage, "name": name, "note": str(exc)})
                continue
            manifest.produced.append(
                ArtifactRecord(
                    name=name,
                    path=str(path),
                    size_bytes=size,
                    modified=modified,
                )
            )

    # Files we did not declare. Reported, not treated as errors -- the pipeline writes more
    # than STAGE_ARTIFACTS names (charts, dashboards, kaggle bookkeeping), and inventing a
    # failure for each would make the manifest noise.
    manifest.unknown_files = sorted(n for n in present if n not in declared_names)
    return manifest


# ---------------------------------------------------------------------------
# Run summary: the roll-up of data the pipeline ALREADY records
# ---------------------------------------------------------------------------


def build_run_summary(
    manifest: RunManifest,
    *,
    status: str = "done",
    events: list[dict[str, Any]] | None = None,
    started_at: str | None = None,
    finished_at: str | None = None,
) -> dict[str, Any]:
    """Roll the run up into one summary dict.

    **No new instrumentation.** ``stage_events`` already records ``step_start`` /
    ``substage_done`` / ``substage_failed`` with elapsed times (its docstring documents
    ``substage_done -> last_event, elapsed``), and this reads them. The gap the comparison found
    was that the information exists and is never rolled up into the completion event, which
    carried only ``message="exit 0"``.
    """
    stages: list[dict[str, Any]] = []
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        kind = str(ev.get("event", ""))
        if kind not in ("substage_done", "substage_failed", "step_start", "substage_start"):
            continue
        stages.append(
            {
                "event": kind,
                "stage": ev.get("stage"),
                "label": ev.get("stage_label") or ev.get("last_event"),
                "index": ev.get("index"),
                "total": ev.get("total"),
                "elapsed_s": ev.get("elapsed"),
                "status": ev.get("status"),
            }
        )

    completed = [s for s in stages if s["event"] == "substage_done"]
    failed = [s for s in stages if s["event"] == "substage_failed"]
    total_elapsed = 0.0
    for s in completed:
        try:
            total_elapsed += float(s.get("elapsed_s") or 0.0)
        except (TypeError, ValueError):
            # INTENTIONAL: a substage elapsed value that is not numeric contributes 0 to the total.
            continue

    return {
        "status": status,
        "started_at": started_at,
        "finished_at": finished_at or datetime.now(UTC).isoformat(),
        "artifacts": manifest.to_dict(),
        "stages": stages,
        "n_stages_completed": len(completed),
        "n_stages_failed": len(failed),
        "stage_elapsed_s": round(total_elapsed, 3),
        # Carried through so the RENDERED report can show it. Without this line the manifest
        # held the step health and the markdown never mentioned it -- verified: the renderer
        # had no reference to `step_health` before this change, so the operator still could not
        # see which steps failed.
        "step_health": manifest.step_health,
        "step_health_summary": manifest.step_health_summary(),
        "failed_steps": manifest.failed_steps,
        "degraded_steps": manifest.degraded_steps,
    }


def render_run_summary_markdown(summary: dict[str, Any]) -> str:
    """A human-readable completion report, grouped by block like Qlib's ``pprint`` headers."""
    lines: list[str] = []
    art = summary.get("artifacts") or {}
    lines.append("# Run Summary")
    lines.append("")
    lines.append(f"- **Status**: {summary.get('status')}")
    lines.append(f"- **Started**: {summary.get('started_at') or 'unknown'}")
    lines.append(f"- **Finished**: {summary.get('finished_at')}")
    lines.append(f"- **Stages completed**: {summary.get('n_stages_completed', 0)}")
    if summary.get("n_stages_failed"):
        lines.append(f"- **Stages failed**: {summary['n_stages_failed']}")
    lines.append(f"- **Stage time (sum of sub-stages)**: {summary.get('stage_elapsed_s', 0)}s")
    lines.append("")

    step_health = summary.get("step_health") or {}
    if step_health:
        lines.append("## Step health")
        lines.append("")
        lines.append(summary.get("step_health_summary") or "")
        lines.append("")
        failed_steps = summary.get("failed_steps") or []
        if failed_steps:
            lines.append("| Step | Subsystem | Error | Tolerated |")
            lines.append("|:-----|:----------|:------|:----------|")
            lines.extend(
                f"| {rec.get('name', '?')} | {rec.get('subsystem') or '-'} "
                f"| {rec.get('error_type') or '-'} | {rec.get('tolerated')} |"
                for rec in failed_steps
            )
            lines.append("")
        degraded_steps = summary.get("degraded_steps") or []
        if degraded_steps:
            lines.append(
                "Steps that ran with less than their declared input: "
                + ", ".join(f"`{r.get('name', '?')}`" for r in degraded_steps)
            )
            lines.append("")
    else:
        # Say so rather than omit the section: silence would read as "no problems".
        lines.append("## Step health")
        lines.append("")
        lines.append(
            "_Not recorded — no step monitor was passed to `run_steps`, so this run cannot "
            "report which steps failed._"
        )
        lines.append("")

    lines.append("## Artifacts")
    lines.append("")
    lines.append(
        f"Produced **{art.get('n_produced', 0)}**; missing **{art.get('n_missing', 0)}** "
        f"(required: **{art.get('n_missing_required', 0)}**)."
    )
    lines.append("")
    outcomes = art.get("stage_outcomes") or {}
    if outcomes:
        lines.append("| Stage | Outcome |")
        lines.append("|:------|:--------|")
        for stage, outcome in outcomes.items():
            lines.append(f"| {stage} | {outcome} |")
        lines.append("")

    produced = art.get("produced") or []
    if produced:
        lines.append("| Artifact | Size (bytes) | Modified |")
        lines.append("|:---------|-------------:|:---------|")
        lines.extend(
            f"| {rec.get('name')} | {rec.get('size_bytes')} | {rec.get('modified')} |"
            for rec in sorted(produced, key=lambda r: str(r.get("name")))
        )
        lines.append("")

    required_missing = art.get("missing_required") or []
    if required_missing:
        lines.append("## Declared but missing (REQUIRED)")
        lines.append("")
        lines.extend(
            f"- `{m.get('name')}` — expected from stage `{m.get('stage')}`"
            for m in required_missing
        )
        lines.append("")

    optional_missing = [m for m in (art.get("missing") or []) if m not in required_missing]
    if optional_missing:
        lines.append("## Declared but not produced (optional)")
        lines.append("")
        lines.extend(f"- `{m.get('name')}` — stage `{m.get('stage')}`" for m in optional_missing)
        lines.append("")

    stages = summary.get("stages") or []
    done = [s for s in stages if s.get("event") == "substage_done" and s.get("elapsed_s")]
    if done:
        lines.append("## Slowest sub-stages")
        lines.append("")
        lines.append("| Stage | Label | Elapsed (s) |")
        lines.append("|:------|:------|------------:|")
        lines.extend(
            f"| {st.get('stage')} | {str(st.get('label'))[:60]} | {st.get('elapsed_s')} |"
            for st in sorted(done, key=lambda x: -float(x.get("elapsed_s") or 0))[:10]
        )
        lines.append("")

    return "\n".join(lines)
