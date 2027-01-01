"""Diff two fact sets -- the harness Step 3 of the Arelle plan needs before any deletion.

`plans/arelle-us-xbrl-migration-plan.md` Step 3: *extract the same filing's facts twice,
once through the current path and once through Arelle, diff on concept name, context end
date, unit and value, and classify every mismatch into exactly one of two buckets* —

* **a bug in the custom parser** (a concept the hand tables dropped or mis-scaled) ->
  the delete path; and
* **a real edge case that must be preserved** (a concept Arelle resolves differently, a
  period the custom parser got right) -> the keep path, named explicitly.

This module is pure: no Arelle import, no network, no I/O. It takes two lists of records
that expose the same five fields and returns a report. That is deliberate -- the plan's
"one conversion" boundary stays in `arelle_facts.py`; this file only compares, so it can
be tested without the dependency.

**Nothing here decides a bucket by itself.** Where a rule can name the likely cause it
records the rule and the evidence (`classified_by="rule"`); everything else is
`classified_by="unclassified"` and must not be reported as resolved. A diff that says
"all clean" while carrying unclassified rows is a lie, so `DiffReport.is_clean` is False
whenever any row is unclassified.
"""

from __future__ import annotations

import html
import math
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "CUSTOM_PARSER_BUG",
    "REAL_EDGE_CASE",
    "TRANSFORM_UNAVAILABLE",
    "DiffReport",
    "Mismatch",
    "diff_fact_sets",
    "fact_key",
]

#: Value comparison tolerance. Values are reported statement figures; a difference below
#: this is float noise, above it is a real disagreement (e.g. a 1000x unit scaling or an
#: unapplied transformation).
_REL_TOL = 1e-9

#: Buckets the plan names. A third value exists only for rows nobody has judged yet -- it
#: is a TODO marker that keeps the report honest rather than a silent default.
CUSTOM_PARSER_BUG = "custom_parser_bug"
REAL_EDGE_CASE = "real_edge_case"
#: R547 -- the fact carries an iXBRL transform Arelle cannot resolve, so Arelle marks it
#: INVALID and `facts()` skips it (measured: the fixture's 17 `ixt-sec:` facts). The row is
#: NOT a defect on either side: the custom reader read the text, Arelle had no transform.
TRANSFORM_UNAVAILABLE = "transform_unavailable"
UNCLASSIFIED = "unclassified"


@dataclass(frozen=True)
class Mismatch:
    """One disagreement between the two fact sets."""

    kind: str  # only_custom | only_arelle | value_differs | date_differs | unit_differs
    key: tuple[str, str, str, str, tuple[tuple[str, str], ...]]
    custom: dict[str, Any] | None = None
    arelle: dict[str, Any] | None = None
    bucket: str = UNCLASSIFIED
    classified_by: str = "none"  # "rule" | "none"
    note: str = ""


@dataclass
class DiffReport:
    """The whole comparison: counts, every mismatch, and whether it is resolved."""

    matched: int = 0
    mismatches: list[Mismatch] = field(default_factory=list)

    @property
    def unclassified(self) -> list[Mismatch]:
        return [m for m in self.mismatches if m.bucket == UNCLASSIFIED]

    @property
    def is_clean(self) -> bool:
        """Clean means: no mismatch at all, OR every mismatch has a judged bucket.

        An empty mismatch list is clean; a list of unjudged rows is NOT, however small.
        """
        return not self.mismatches or not self.unclassified

    def counts(self) -> dict[str, int]:
        out = {"matched": self.matched, "mismatches": len(self.mismatches)}
        for m in self.mismatches:
            out[m.bucket] = out.get(m.bucket, 0) + 1
        return out


def _as_dict(record: Any) -> dict[str, Any]:
    """Accept a FactRecord, a dict, or any object with the five fields."""
    if isinstance(record, dict):
        return record
    return {
        "qname": getattr(record, "qname", ""),
        "value": getattr(record, "fact_value", getattr(record, "value", "")),
        "unit": getattr(record, "fact_unit", getattr(record, "unit", "")),
        "context_end_date": getattr(record, "context_end_date", ""),
        "context_start_date": getattr(record, "context_start_date", ""),
        "dimensions": getattr(record, "dimensions", {}) or {},
    }


def fact_key(record: Any) -> tuple[str, str, str, str, tuple[tuple[str, str], ...]]:
    """The identity of a fact for comparison: concept, period, unit, dimensions.

    The period is (start, end) -- BOTH, because a 10-Q reports the three-month AND the
    nine-month period ending on the SAME date (measured: the committed fixture has 5
    (start, end) pairs, two ending 2026-06-27). Keying on the end date alone collided those
    two periods and silently dropped one figure: 858 facts collapsed to 634 keys before
    the start date was added.

    Dimensions are normalised to a sorted tuple of (qname, member) pairs so a dict's
    insertion order cannot make two identical contexts compare unequal.
    """
    d = _as_dict(record)
    dims = tuple(sorted((str(k), str(v)) for k, v in (d.get("dimensions") or {}).items()))
    return (
        str(d.get("qname", "")),
        str(d.get("context_end_date", "")),
        str(d.get("unit", "")),
        str(d.get("context_start_date", "")),
        dims,
    )


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _strip_markup(value: Any) -> str:
    """The TEXT of a non-numeric value, with any escaped XHTML removed.

    R544: for an `escape="true"` fact Arelle returns the INNER XML (its `rawValue` calls
    `XmlUtil.innerText(ixEscape=...)`, which re-serialises the child elements), while a
    plain XML reader returns the flattened text. Same fact, same text, different markup --
    so the comparison strips tags and collapses whitespace before deciding they differ.

    Measured on the committed fixture: 27 facts carry `escape="true"`; NONE of them maps to
    a canonical field, so this never touches a statement figure.
    """
    text = str(value)
    # Arelle's escaped read ESCAPES the markup as ENTITIES (`&lt;div&gt;`), not as literal
    # tags, so unescape first and then strip. Measured on the fixture: 23 value_differs rows
    # survived the literal-tag strip for exactly this reason.
    text = html.unescape(text)
    # Tags are removed to EMPTY, not to a space. A plain XML reader's `itertext()` drops
    # tags without inserting anything, so replacing a tag with " " introduced a space where
    # the other side had none: measured on
    # `us-gaap:BasisOfAccountingPolicyPolicyTextBlock` the readings differed at char 37,
    # `...PreparationThe condensed...` vs `...Preparation The condensed...`. Empty agrees.
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _values_agree(a: Any, b: Any) -> bool:
    fa, fb = _to_float(a), _to_float(b)
    if fa is None or fb is None:
        # A non-numeric fact (a text note): compare the TEXT, not the markup.
        return _strip_markup(a) == _strip_markup(b)
    if fa == fb:
        return True
    if fa == 0 or fb == 0:
        return False
    return math.isclose(fa, fb, rel_tol=_REL_TOL)


def _index(records: Iterable[Any]) -> tuple[dict[tuple, dict[str, Any]], dict[tuple, list]]:
    """Index by fact_key, and REPORT any duplicate key whose values disagree.

    Measured on the committed fixture: 858 facts give 776 distinct keys, and of the 67
    duplicate keys 66 agree in value (the same fact repeated in the document) while 1
    carries four different values. A last-one-wins index would drop the disagreeing ones
    silently -- so the conflicts come back with the index and become mismatches.

    Returns (index, conflicts) where conflicts maps key -> list of distinct values.
    """
    groups: dict[tuple, list[dict[str, Any]]] = {}
    for rec in records:
        groups.setdefault(fact_key(rec), []).append(_as_dict(rec))

    index: dict[tuple, dict[str, Any]] = {}
    conflicts: dict[tuple, list] = {}
    for key, group in groups.items():
        index[key] = group[0]
        values = [g.get("value") for g in group]
        if len(group) > 1:
            distinct = []
            for v in values:
                if not any(_values_agree(v, seen) for seen in distinct):
                    distinct.append(v)
            if len(distinct) > 1:
                conflicts[key] = distinct
    return index, conflicts


def diff_fact_sets(custom: Iterable[Any], arelle: Iterable[Any]) -> DiffReport:
    """Compare a fact set from the current path against the same filing from Arelle.

    Matched = same key and agreeing value. Anything else is a Mismatch, with a rule-based
    bucket where the evidence allows one and `unclassified` otherwise.
    """
    custom_list = list(custom)
    arelle_list = list(arelle)
    custom_index, custom_conflicts = _index(custom_list)
    arelle_index, arelle_conflicts = _index(arelle_list)

    report = DiffReport()

    for side, conflicts in (("custom", custom_conflicts), ("arelle", arelle_conflicts)):
        for key, values in conflicts.items():
            report.mismatches.append(
                Mismatch(
                    kind=f"duplicate_key_{side}",
                    key=key,
                    note=(
                        "the same concept/period/unit/dimensions appears with "
                        f"{len(values)} different values {values[:4]} on the {side} side: "
                        "a key that is missing a discriminating field, or a real conflict"
                    ),
                )
            )

    for key in sorted(set(custom_index) | set(arelle_index)):
        c = custom_index.get(key)
        a = arelle_index.get(key)
        if c is not None and a is not None:
            if _values_agree(c.get("value"), a.get("value")):
                report.matched += 1
                continue
            report.mismatches.append(
                Mismatch(
                    kind="value_differs",
                    key=key,
                    custom=c,
                    arelle=a,
                    bucket=UNCLASSIFIED,
                    note=(
                        "same concept/date/unit/dimensions, different value -- either a "
                        "transform/scale bug on one side (an ixt-sec fact without the SEC "
                        "transform plugin is the known case) or a real restatement"
                    ),
                )
            )
            continue

        if c is not None:
            # Only the custom path has it: either the custom parser invented it (a bug in
            # the custom parser) or Arelle filtered it for a reason we must preserve.
            #
            # R547 -- the MEASURED cause of all 17 rows in this filing: an `ixt-sec:*`
            # transform. Arelle cannot resolve it (the SEC plugin is not in the
            # arelle-release wheel), so it marks the fact INVALID and `facts()` skips it.
            # Before this rule those rows fell through to the dimension rule below and were
            # bucketed `real_edge_case` with the note "carries dimensions the Arelle path
            # excluded" -- a WRONG reason (14 of 17). Measured: 858 - 841 = 17, exactly the
            # 17 ixt-sec facts, so this is the whole only_custom population.
            fmt = str(c.get("format") or "")
            if fmt.startswith("ixt-sec:"):
                report.mismatches.append(
                    Mismatch(
                        kind="only_custom",
                        key=key,
                        custom=c,
                        bucket=TRANSFORM_UNAVAILABLE,
                        classified_by="rule",
                        note=(
                            f"the fact's {fmt} transform is not resolvable by Arelle (the "
                            "SEC plugin is not in the arelle-release wheel), so facts() "
                            "skips it as INVALID; the custom reader read the text"
                        ),
                    )
                )
            elif c.get("dimensions"):
                report.mismatches.append(
                    Mismatch(
                        kind="only_custom",
                        key=key,
                        custom=c,
                        bucket=REAL_EDGE_CASE,
                        classified_by="rule",
                        note="carries dimensions the Arelle path excluded; preserve",
                    )
                )
            else:
                report.mismatches.append(Mismatch(kind="only_custom", key=key, custom=c))
            continue

        # Only Arelle has it: the custom parser dropped it -- the documented
        # "# Unmapped edgartools concept" drop is the precedent for this bucket.
        report.mismatches.append(
            Mismatch(
                kind="only_arelle",
                key=key,
                arelle=a,
                bucket=CUSTOM_PARSER_BUG,
                classified_by="rule",
                note="the custom path has no row for this fact: it was dropped or unmapped",
            )
        )

    return report
