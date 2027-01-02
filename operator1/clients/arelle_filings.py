"""Locate the primary Inline XBRL document for a US filing (R549).

Step 4 of `plans/arelle-us-xbrl-migration-plan.md` deletes the edgartools statement path.
That path got its filing list from `edgartools`; the Arelle path needs the DOCUMENT itself
-- the Inline XBRL `.htm` that `arelle_facts.load_filing` opens. This module is that
missing prerequisite and nothing more: it reads the SEC's own submissions JSON, picks the
filing, and builds the archive URL.

Two facts are measured, not assumed:

* **The archive URL needs the accession WITHOUT dashes.** Measured: with the dashes
  (`.../0000320193-26-000020/aapl-20260627.htm`) SEC returns **403**; without them
  (`.../000032019326000020/aapl-20260627.htm`) it returns **200**.
* **The submissions JSON carries everything needed.** Measured on CIK0000320193: the
  `filings.recent` arrays carry `accessionNumber`, `primaryDocument`, `form`, `filingDate`,
  `reportDate` and `isInlineXBRL` -- so no extra request is required to pick a filing.

The shape of the payload is pinned by the committed fixture
`tests/fixtures/sec/submissions_cik0000320193_10qk.json` (the 44 10-Q/10-K/20-F rows of
that payload, trimmed from the 163,613-byte document -- measured). A drift there means SEC
changed the payload and this module must be re-checked.

This module does NOT download anything and holds no state: the caller fetches (or reads a
committed fixture) and passes the payload in, which is what makes it testable offline.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

__all__ = [
    "ARCHIVE_HOST",
    "DEFAULT_WINDOW_DAYS",
    "FilingDoc",
    "document_url",
    "filings_from_submissions",
    "latest_filing",
    "select_filings",
]

ARCHIVE_HOST = "https://www.sec.gov/Archives/edgar/data"

#: The forms whose statements this pipeline reads. `20-F` is included because the plan's
#: table names it beside 10-K/10-Q for the filing-date map (`_build_filing_date_map`).
DEFAULT_FORMS = ("10-K", "10-Q", "20-F")

#: How far back the statement window reaches. The edgartools path it replaces filtered its
#: rows with `now() - Timedelta(days=730)`; the same two years are kept here, named.
DEFAULT_WINDOW_DAYS = 730


@dataclass(frozen=True)
class FilingDoc:
    """One filing as the submissions payload describes it."""

    company_cik: str
    accession: str
    primary_document: str
    form: str
    filed_on: str
    period_end: str

    @property
    def is_inline_xbrl(self) -> bool:
        """Whether the primary document is Inline XBRL (the only shape Arelle can load)."""
        return self.primary_document.lower().endswith((".htm", ".html"))


def filings_from_submissions(
    payload: dict[str, Any],
    forms: tuple[str, ...] = DEFAULT_FORMS,
) -> list[FilingDoc]:
    """Every filing in a submissions payload whose form is in `forms`.

    The payload's `filings.recent` is a dict of PARALLEL ARRAYS (one list per field), not a
    list of objects -- measured on the real payload. A row missing its accession or its
    primary document cannot be opened, so it is skipped and logged rather than returned
    half-built.
    """
    company_cik = str(payload.get("cik") or "")
    recent = (payload.get("filings") or {}).get("recent") or {}
    accessions = recent.get("accessionNumber") or []
    out: list[FilingDoc] = []
    for i, accession in enumerate(accessions):
        form = str((recent.get("form") or [""] * len(accessions))[i] or "")
        if form not in forms:
            continue
        primary = str((recent.get("primaryDocument") or [""] * len(accessions))[i] or "")
        if not accession or not primary:
            logger.debug("skipping %s row %d: no accession or primary document", form, i)
            continue
        out.append(
            FilingDoc(
                company_cik=company_cik,
                accession=str(accession),
                primary_document=primary,
                form=form,
                filed_on=str((recent.get("filingDate") or [""] * len(accessions))[i] or ""),
                period_end=str((recent.get("reportDate") or [""] * len(accessions))[i] or ""),
            )
        )
    return out


def document_url(filing: FilingDoc) -> str:
    """The archive URL of a filing's primary document.

    The accession's dashes MUST be removed -- measured: the dashed form returns 403 and the
    undashed form returns 200 for the same document.
    """
    cik = filing.company_cik.lstrip("0") or "0"
    accession = filing.accession.replace("-", "")
    return f"{ARCHIVE_HOST}/{cik}/{accession}/{filing.primary_document}"


def latest_filing(
    payload: dict[str, Any],
    forms: tuple[str, ...] = DEFAULT_FORMS,
) -> FilingDoc | None:
    """The most recently FILED document among `forms`, or None.

    Ordered by `filed_on` (not by position in the payload): the payload is documented as
    most-recent-first, but relying on that ordering would break silently if SEC changed it,
    and a filed_on sort is the same answer with an explicit reason.
    """
    candidates = filings_from_submissions(payload, forms)
    if not candidates:
        return None
    return max(candidates, key=lambda f: (f.filed_on, f.accession))


def select_filings(
    payload: dict[str, Any],
    forms: tuple[str, ...] = DEFAULT_FORMS,
    within_days: int = DEFAULT_WINDOW_DAYS,
    today: dt.date | None = None,
) -> list[FilingDoc]:
    """The filings inside the statement window, newest period first.

    `today` is a parameter, not an ambient `date.today()` call: the edgartools path this
    replaces filtered on `pd.Timestamp.now()`, which makes every result depend on the clock
    and is why its window could not be tested. A row whose `period_end` is missing or not an
    ISO date cannot be placed in a window, so it is skipped (logged) rather than guessed at.
    """
    if today is None:
        today = dt.date.today()
    cutoff = today - dt.timedelta(days=within_days)
    out: list[FilingDoc] = []
    for doc in filings_from_submissions(payload, forms):
        try:
            period_end = dt.date.fromisoformat(doc.period_end)
        except ValueError:
            logger.debug(
                "skipping %s: period_end %r is not an ISO date", doc.accession, doc.period_end
            )
            continue
        if period_end >= cutoff:
            out.append(doc)
    return sorted(out, key=lambda f: (f.period_end, f.filed_on), reverse=True)
