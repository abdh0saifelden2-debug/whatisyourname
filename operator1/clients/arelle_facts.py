"""Arelle as the XBRL fact layer for US filings (plans/arelle-us-xbrl-migration-plan.md).

R531. The custom US-GAAP XBRL layer in `us_edgar.py` was 665 lines of hand tables and a
fuzzy substring chain (R527 measured it; contract 206 / R415 pinned `_map_xbrl_concept`).
This module is the replacement edge, built to the plan's PART 3 boundary:

* **Arelle's own model is the boundary type.** `load_filing` returns Arelle's `ModelXbrl`
  and `facts` reads Arelle's `ModelFact`. There is no `XBRLExtractor`/`XBRLClient` class
  and no second fact model -- the operator's own warning was that a wrapper around Arelle
  with our own fact model is "contract 206 with extra steps".
* **One flat record, derived once, at the edge.** `FactRecord` holds exactly the fields we
  read from Arelle (qname, value, unit, context end date, dimensions, filing id) and no
  logic. Everything downstream (PIT stamping, canonical names) reads that record; the
  canonical vocabulary stays ours (`canonical_translator.py`).
* **Functions, not a client object.** `load_filing`, `facts`, `validate` -- no state, no
  hidden mapping, nothing to get out of sync with the taxonomy.
* **The point-in-time layer is NOT here.** `available_at` stays in our PIT code
  (`_build_filing_date_map`, `pit_registry.py`) and sits AFTER this module's output; Arelle
  has no notion of when a fact became knowable.

Arelle is imported lazily inside the functions so this module imports cleanly without the
dependency (the venv on this laptop cannot install it -- hunt-mode hardening H3 blocks
package installs; CI installs from `requirements.txt`, where the pin now lives).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

#: SEC fair-access requires a declared User-Agent on every request; Arelle sends this on
#: its taxonomy fetches (arelle-release 2.49.0 `RuntimeOptions.httpUserAgent`).
_DEFAULT_USER_AGENT = "Operator1 research contact@example.com"

#: `arelle.XmlValidateConst.INVALID` - a fact whose value did not resolve (measured: 17 of the
#: fixture's 619 formatted facts are `ixt-sec`, which needs the SEC transform plugin).
_XBRL_INVALID = 2

__all__ = [
    "FactRecord",
    "facts",
    "load_filing",
    "statement_rows",
    "validate",
]


@dataclass(frozen=True)
class FactRecord:
    """One XBRL fact, flattened from Arelle's model at the boundary.

    Deliberately dumb: no parsing, no mapping, no fallback. `qname` is the QName Arelle
    resolved (``us-gaap:Revenues``), not a canonical name -- the canonical translation is
    ours and happens downstream. `dimensions` is a plain ``{qname: member}`` dict so a
    caller can filter consolidated facts without knowing Arelle's types.

    Pinned by `tests/test_contracts_arelle_facts.py::test_the_record_fields_are_the_ones_we_read`
    (the field list is compared against the dataclass, so a field added here cannot be
    added silently).
    """

    qname: str
    # Named `fact_value` / `fact_unit`, not `value` / `unit`: those two names are shared
    # with `StepResult.value` and `MetricSpec.unit`, and a SHARED dataclass field name is
    # invisible to the write-only guard in `tests/test_dead_dataclass_fields.py` (measured:
    # the shared-name count went 121 -> 123 with the plain names, failing that guard).
    fact_value: str
    fact_unit: str
    context_end_date: str
    context_start_date: str = ""
    dimensions: dict[str, str] = field(default_factory=dict)
    filing_id: str = ""


def load_filing(
    filing_path: str | Path,
    packages_dir: str | Path | None = None,
    *,
    offline: bool = False,
    cache_directory: str | Path | None = None,
    validate_efm: bool = False,
    validate_calc: bool = False,
    plugins: list[str] | None = None,
    user_agent: str = _DEFAULT_USER_AGENT,
) -> Any:
    """Load one filing with Arelle and return its ``ModelXbrl``.

    Parameters
    ----------
    filing_path:
        The Inline XBRL document (or instance) to load.
    packages_dir:
        Directory of taxonomy packages. Arelle resolves the DTS from these instead of
        fetching the taxonomy -- the operator's cold-start pitfall, mitigated by caching.
    offline:
        Default ``False``, and that default is MEASURED, not a preference. A US filing's
        schema imports its taxonomies from the network -- the committed fixture's `.xsd`
        alone has 8 external `schemaLocation`s (us-gaap-2025, srt-2025, dei-2025,
        ecd-2025, and the XBRL core schemas at www.xbrl.org) -- so an offline run can only
        succeed once those taxonomies are already in `packages_dir`/`cache_directory`.
        Pass ``offline=True`` for the repeat run after a warm cache; it will NOT work on a
        cold cache. (The first version of this adapter defaulted to ``True`` and its test
        asserted an offline load of the fixture, which could only fail -- fixed in R531c.)
    validate_efm, validate_calc:
        Turn on Arelle's EDGAR Filer Manual validation and its calculation-consistency
        tree. These are the capabilities the plan says the repo does not have at all
        (R527 PART 0 measured no EFM/calculation check anywhere).
    plugins:
        Arelle plugin names/paths, passed as a PIPE-JOINED string.

    **SEC Inline XBRL transformation plugin.** A US filing declares
    ``xmlns:ixt-sec="...sec.gov/inlineXBRL/transformation/2015-08-31"`` (measured in the
    committed fixture's document) and Arelle's core ixt registry does NOT know that
    namespace -- its 5 registries are the xbrl.org ones (2010/2011/2015-02-26/2020/2022,
    `FunctionIxt.ixtNamespacesByVersion`). Loading such a filing without the SEC transform
    plugin therefore logs, per fact, *"has unrecognized transformation namespace
    .../2015-08-31"*: the values still parse, but the transformation (the scale/sign
    handling the SEC rules define) is not applied. The plugin is the one the SEC maintains
    in `github.com/Arelle/EDGAR` (that is what the researched project
    `zhiyuan-95/EDGAR-AND-MORE` pins and loads via `plugins=`); pass its path here to get
    the correct numeric transformation. This adapter does NOT vendor it: it is a network
    artifact with its own integrity check, so the caller supplies it.
    """
    # Fail on a missing filing BEFORE importing Arelle: a bad path must not depend on the
    # optional dependency being installed (measured: the first ordering raised
    # ModuleNotFoundError for a path that did not exist).
    path = Path(filing_path)
    if not path.exists():
        raise FileNotFoundError(f"filing not found: {path}")

    from arelle.api.Session import Session
    from arelle.RuntimeOptions import RuntimeOptions

    # R531b -- four corrections, each forced by reading a project that actually uses
    # Arelle (plans/arelle-us-xbrl-migration-plan.md PART 1b), and each checked against
    # the 2.49.0 wheel:
    #   * `plugins` is `Optional[str]`, a PIPE-JOINED string -- not a list.  A list here
    #     raises, so the first adapter's `list(plugins)` could never have worked.
    #   * `keepOpen=True` is required to read the model afterwards: with it false,
    #     `CntlrCmdLine` calls `modelManager.close(modelXbrl)` BEFORE validation.
    #   * `logFile="logToBuffer"` is required for `session.get_logs()`: `Session.run`
    #     sets `logToBuffer=options.logFile == "logToBuffer"`, so without it the buffer
    #     is empty and validation messages are lost.
    #   * `httpUserAgent` -- the SEC requires a declared User-Agent; an Arelle run without
    #     one is throttled or refused.
    options = RuntimeOptions(
        entrypointFile=str(path),
        validate=bool(validate_efm or validate_calc),
        validateEFM=validate_efm,
        validateEFMCalcTree=validate_calc,
        internetConnectivity="offline" if offline else "online",
        workOffline=offline,
        cacheDirectory=str(cache_directory) if cache_directory else None,
        packages=[str(packages_dir)] if packages_dir else None,
        plugins="|".join(plugins) if plugins else None,
        httpUserAgent=user_agent,
        internetTimeout=60,
        logFile="logToBuffer",
        logLevel="WARNING",
        logTextMaxLength=10_000,
        keepOpen=True,
        disablePersistentConfig=True,
    )

    with Session() as session:
        succeeded = session.run(options)
        models = session.get_models()
        if not succeeded or not models:
            raise RuntimeError(f"Arelle could not load {path}")
        model = models[0]
        # The log must be read while the session is still open (the buffer belongs to it).
        try:
            model.arelle_log_json = session.get_logs("json")  # type: ignore[attr-defined]
        except Exception as exc:  # a log failure must not lose the facts
            logger.debug("Arelle log could not be read: %s", exc)
    return model


def facts(model: Any, filing_id: str = "") -> list[FactRecord]:
    """Flatten Arelle's facts into :class:`FactRecord` -- the ONE conversion in the repo.

    Reads only what the record carries: Arelle's resolved QName, the value, the unit, the
    context's end date, and the context's dimensions. Nil facts are skipped (they carry no
    value; keeping them would put an empty string where a number is expected).
    """
    out: list[FactRecord] = []
    # `model.facts` is a `list[ModelFact]` in Arelle 2.49 (`ModelXbrl.py`: `self.facts:
    # list[ModelFact] = []`).  A `.values()` call here crashed on CI the first time the
    # fixture was actually loaded: "AttributeError: 'list' object has no attribute
    # 'values'" -- the stub model in the contract test had modelled it as a dict, which
    # is exactly the shape a stub can hide.  `factsByLocalName` (a dict) is a different
    # API and not used here.
    all_facts = model.facts
    if isinstance(all_facts, dict):  # tolerate an older/other Arelle shape
        all_facts = list(all_facts.values())
    for fact in all_facts:
        if getattr(fact, "isNil", False):
            continue
        # R533: an Inline XBRL fact whose `format` namespace Arelle does not recognise
        # (a US filing's `ixt-sec` 2015-08-31 unless the SEC transform plugin is loaded)
        # is marked invalid and its `.value` becomes the string sentinel
        # "(ixTransformValueError)" (`ModelValue.INVALIDixVALUE`, a `str` subclass).
        # Emitting that as a value would look like data; skip the fact and say so.
        if getattr(fact, "xValid", None) == _XBRL_INVALID:
            logger.debug("skipping fact %s: its transformation did not resolve", fact.qname)
            continue
        qname = fact.qname
        context = fact.context
        end_date = ""
        start_date = ""
        dimensions: dict[str, str] = {}
        if context is not None:
            end = getattr(context, "endDate", None) or getattr(context, "instantDate", None)
            end_date = end.isoformat() if isinstance(end, date) else str(end or "")
            # R536: a 10-Q reports the three-month AND the nine-month period ending on the
            # SAME date (measured: the fixture has 5 (start, end) pairs, two of them ending
            # 2026-06-27). Without the start date the two periods collide on one key and one
            # figure is silently dropped.
            start = getattr(context, "startDatetime", None)
            if start is not None:
                start_date = start.date().isoformat() if hasattr(start, "date") else str(start)
            for dim_qname, dim_value in (getattr(context, "qnameDims", None) or {}).items():
                member = getattr(dim_value, "memberQname", None)
                if member is not None:
                    dimensions[str(dim_qname)] = str(member)
                else:
                    # R542: a TYPED dimension has no memberQname -- `ModelDimensionValue.
                    # memberQname` returns None unless `isExplicit` (measured in the wheel:
                    # `if self.isExplicit and self.xValid >= VALID: ... else: None`).  Leaving
                    # it "" collapsed FOUR contexts differing only by their typed start-date
                    # into one diff key: the Step 3 report showed 4 different values under
                    # `RevenueRemainingPerformanceObligationExpectedTimingOfSatisfactionStartDateAxis`
                    # (typical for a typed date dimension).  The typed value is the text of
                    # the typedMember's child element (`typedMember` -> `...domain` = 2026-06-28).
                    typed = getattr(dim_value, "typedMember", None)
                    dimensions[str(dim_qname)] = (
                        (typed.textValue or "").strip() if typed is not None else ""
                    )
        unit = getattr(fact, "unitID", None) or ""
        out.append(
            FactRecord(
                qname=str(qname),
                fact_value=str(fact.value) if fact.value is not None else "",
                fact_unit=str(unit),
                context_end_date=end_date,
                context_start_date=start_date,
                dimensions=dimensions,
                filing_id=filing_id,
            )
        )
    return out


def validate(model: Any) -> list[dict[str, str]]:
    """Return Arelle's validation messages as plain dicts.

    Reads the SESSION JSON log, not `model.errors`.  That is not a preference: checked
    against `arelle/logging/handlers/LogHandlerWithXml.recordToJson`, a logged entry is
    `{"code", "level", "refs", "message": {"text", "args"}}`, and the community usage
    (`climateandtech/report-analyst`, plan PART 1b) filters `entry["level"] != "info"` and
    reads `entry["message"]["text"]`.  `model.errors` is not that structure, so reading it
    would silently return nothing -- a validator that always says clean.

    The log is captured by `load_filing` onto the model as `arelle_log_json` while the
    session is still open (the buffer belongs to the session).

    An empty list means "no message", which is NOT the same as "valid": an unvalidated run
    also returns nothing, so callers must have asked for validation
    (`load_filing(..., validate_efm=True)`).
    """
    import json

    raw = getattr(model, "arelle_log_json", "") or ""
    if not raw:
        return []
    try:
        entries = json.loads(raw).get("log", [])
    except (ValueError, AttributeError):
        logger.warning("Arelle log was not JSON; validation messages unreadable")
        return []
    return [
        {
            "code": str(entry.get("code", "")),
            "severity": str(entry.get("level", "")),
            "message": str((entry.get("message") or {}).get("text", "")),
        }
        for entry in entries
        if str(entry.get("level", "")).lower() != "info"
    ]


# ---------------------------------------------------------------------------
# R532 -- Step 2 of the plan: the facts become the statement frames the pipeline takes.
#
# The hand-off the operator asked about ("does Arelle give the data to the next stage"):
#   ModelXbrl -> facts() -> statement_rows() -> translate_financials() -> pivot_to_canonical_wide()
#   -> CacheHandler.build_from_filings(income_df, balance_df, cashflow_df, quotes_df)
#
# `statement_rows` produces the EXACT row shape `_fetch_statement_edgartools` produced
# (`concept`, `value`, `filing_date`, `report_date`, `period_type`, `form`), and
# `translate_financials` then maps `concept` (a `us-gaap:...` QName) to the canonical name
# through the `_USGAAP_MAP` that already exists -- NOT a new table (clause 14).
#
# The two rules that make the selection EXACT rather than a proxy:
#
# * **Statement classification comes from the filing's own presentation roles**, not from a
#   concept list: the fixture's `_pre.xml` carries 50 roles, including
#   `CONDENSEDCONSOLIDATEDSTATEMENTSOFOPERATIONSUnaudited`,
#   `CONDENSEDCONSOLIDATEDBALANCESHEETSUnaudited` and
#   `CONDENSEDCONSOLIDATEDSTATEMENTSOFCASHFLOWSUnaudited`. Arelle exposes these as
#   `model.relationshipSet(XbrlConst.parentChild, role)`; the role label is lowercased and
#   matched on `income`/`operations`, `balance`/`financial position`, `cash flow`/`cashflow`.
# * **Consolidated selection is by `context.qnameDims`** -- the real dimension metadata.
#   Measured on the committed fixture: **150 of 161 contexts carry dimensions**, so reading
#   every fact would let segment revenue masquerade as total revenue (the same data-loss
#   class `tests/test_pit_us_edgar.py:105` documents). The old companyfacts path could only
#   guess with the `frame` field because SEC's JSON flattens contexts and drops the
#   dimensions; Arelle does not flatten, so the rule is exact here and the `frame`
#   heuristic is not carried over.
# ---------------------------------------------------------------------------

#: The XBRL presentation parent-child arcrole URI. Literal, not `arelle.XbrlConst.parentChild`:
#: the value is fixed by the XBRL 2.1 spec and imported from the 2.49.0 wheel
#: (`XbrlConst.parentChild = "http://www.xbrl.org/2003/arcrole/parent-child"`), and importing
#: arelle for one constant would make this logic untestable without the package -- the whole
#: point of the boundary is that only the MODEL comes from Arelle.
_PARENT_CHILD_ARCROLE = "http://www.xbrl.org/2003/arcrole/parent-child"

#: Presentation-role substrings that identify each statement. Lowercased; matched against
#: the role's definition text (which is what the filing itself writes).
_STATEMENT_ROLE_HINTS = {
    "income": ("operations", "income statement", "statementofoperations", "profitandloss"),
    "balance": (
        "balancesheet",
        "balance sheet",
        "financialposition",
        "statementoffinancialposition",
    ),
    "cashflow": ("cashflow", "cash flow", "statementofcashflows"),
}


def _statement_of_role(role_text: str) -> str:
    """Return 'income' | 'balance' | 'cashflow' | '' for a presentation role's text."""
    low = (role_text or "").lower().replace(" ", "")
    for statement, hints in _STATEMENT_ROLE_HINTS.items():
        for hint in hints:
            if hint.replace(" ", "") in low:
                return statement
    return ""


#: The six columns every statement frame carries, filled or empty. Declared once so the
#: producer and any emptiness guard cannot drift (clause 14).
_STATEMENT_COLUMNS = (
    "concept",
    "value",
    "filing_date",
    "report_date",
    "period_type",
    "form",
)


def statement_rows(
    model: Any,
    filing_date: str | None = None,
    form: str = "10-Q",
) -> dict[str, pd.DataFrame]:
    """Build the three long-format statement frames from an Arelle model.

    Returns ``{"income": df, "balance": df, "cashflow": df}``, each with the columns
    ``concept``, ``value``, ``filing_date``, ``report_date``, ``period_type``, ``form`` --
    the shape `_fetch_statement_edgartools` produced, so `translate_financials` and
    everything downstream are unchanged.

    A concept is assigned to a statement by the presentation role that lists it, so a
    filing's own structure decides, not a hand list. A concept listed by several roles goes
    to the first statement that claims it (roles are iterated in the model's order).

    Facts whose context carries ANY dimension are skipped: that keeps only consolidated
    (undimensioned) totals, which is the rule the companyfacts path could only approximate.
    """
    # concept QName -> statement, from the presentation roles
    concept_statement: dict[str, str] = {}
    for role_uri, role_types in (getattr(model, "roleTypes", None) or {}).items():
        definition = ""
        for rt in role_types:
            definition = getattr(rt, "definition", "") or ""
            if definition:
                break
        statement = _statement_of_role(definition or role_uri)
        if not statement:
            continue
        try:
            rels = model.relationshipSet(_PARENT_CHILD_ARCROLE, role_uri)
        except Exception as exc:  # a malformed role must not kill the whole extraction
            logger.debug("role %s has no readable presentation set: %s", role_uri, exc)
            continue
        for rel in rels.modelRelationships:
            for end in (getattr(rel, "fromModelObject", None), getattr(rel, "toModelObject", None)):
                qn = getattr(end, "qname", None)
                if qn is not None:
                    key = str(qn)
                    concept_statement.setdefault(key, statement)

    rows: dict[str, list[dict]] = {"income": [], "balance": [], "cashflow": []}
    all_facts = model.facts
    if isinstance(all_facts, dict):
        all_facts = list(all_facts.values())
    for fact in all_facts:
        if getattr(fact, "isNil", False):
            continue
        concept = str(fact.qname)
        statement = concept_statement.get(concept)
        if not statement:
            continue
        context = fact.context
        if context is None:
            continue
        if getattr(context, "qnameDims", None):
            continue  # a dimensional fact: segment/product/geography, not the total
        end = getattr(context, "endDate", None) or getattr(context, "instantDate", None)
        if end is None:
            continue
        try:
            value = float(str(fact.value).replace(",", ""))
        except (TypeError, ValueError) as exc:
            # Not a silent drop: a numeric concept with an unparseable value is a real
            # data problem, so it is logged at DEBUG with the reason (a text note is the
            # expected case and is common -- a filing has hundreds of them).
            logger.debug("skipping non-numeric fact %s=%r: %s", concept, fact.value, exc)
            continue
        rows[statement].append(
            {
                "concept": concept,
                "value": value,
                "filing_date": filing_date or end.isoformat(),
                "report_date": end.isoformat(),
                "period_type": "annual" if form in ("10-K", "20-F", "40-F") else "quarterly",
                "form": form,
            }
        )

    # An empty statement keeps the SAME six columns as a filled one (clause 15a: one shape).
    # Measured before this: a filing with no balance-sheet fact returned a frame with ZERO
    # columns, so a caller that indexes `df["period_type"]` had to guard emptiness first --
    # the shape depended on the data instead of on the vocabulary.
    return {
        name: pd.DataFrame(rs) if rs else pd.DataFrame(columns=list(_STATEMENT_COLUMNS))
        for name, rs in rows.items()
    }
