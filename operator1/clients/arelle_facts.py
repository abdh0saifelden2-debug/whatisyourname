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

logger = logging.getLogger(__name__)

#: SEC fair-access requires a declared User-Agent on every request; Arelle sends this on
#: its taxonomy fetches (arelle-release 2.49.0 `RuntimeOptions.httpUserAgent`).
_DEFAULT_USER_AGENT = "Operator1 research contact@example.com"

__all__ = [
    "FactRecord",
    "facts",
    "load_filing",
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
    for fact in model.facts.values():
        if getattr(fact, "isNil", False):
            continue
        qname = fact.qname
        context = fact.context
        end_date = ""
        dimensions: dict[str, str] = {}
        if context is not None:
            end = getattr(context, "endDate", None) or getattr(context, "instantDate", None)
            end_date = end.isoformat() if isinstance(end, date) else str(end or "")
            for dim_qname, dim_value in (getattr(context, "qnameDims", None) or {}).items():
                member = getattr(dim_value, "memberQname", None)
                dimensions[str(dim_qname)] = str(member) if member is not None else ""
        unit = getattr(fact, "unitID", None) or ""
        out.append(
            FactRecord(
                qname=str(qname),
                fact_value=str(fact.value) if fact.value is not None else "",
                fact_unit=str(unit),
                context_end_date=end_date,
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
