"""R549: three-hundred-and-forty-first contract -- the filing locator Step 4 needs.

Step 4 of `plans/arelle-us-xbrl-migration-plan.md` deletes the edgartools statement path.
That path got its filing list from `edgartools` (`company.get_filings(...)`); the Arelle
path needs the DOCUMENT -- the Inline XBRL `.htm` that `arelle_facts.load_filing` opens.
`operator1/clients/arelle_filings.py` is that missing piece, and this file pins it.

Two facts are MEASURED, not assumed, and both are pinned here:

* **The archive URL needs the accession WITHOUT dashes.** With the dashes
  (`.../0000320193-26-000020/aapl-20260627.htm`) SEC answers **403**; without them
  (`.../000032019326000020/aapl-20260627.htm`) it answers **200** for the same document.
* **The submissions payload nests the arrays under `filings.recent`** -- a dict of PARALLEL
  ARRAYS, not a list of objects (measured by streaming
  `https://data.sec.gov/submissions/CIK0000320193.json`: top-level keys included `filings`,
  and `filings.recent` carried `accessionNumber`, `primaryDocument`, `form`, `filingDate`,
  `reportDate`, `isInlineXBRL`).

The committed fixture `tests/fixtures/sec/submissions_cik0000320193_10qk.json` is the 44
10-Q/10-K rows of that payload, trimmed from the 163,613-byte document (measured). It is
re-nested under `filings.recent` exactly as the real payload is, so a locator that reads
the wrong path fails here instead of on CI.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from operator1.clients.arelle_filings import (
    ARCHIVE_HOST,
    DEFAULT_FORMS,
    FilingDoc,
    document_url,
    filings_from_submissions,
    latest_filing,
)

_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "sec" / "submissions_cik0000320193_10qk.json"
)

#: The accession the committed Arelle filing fixture belongs to (measured): the Inline XBRL
#: document `aapl-20260627.htm` is `0000320193-26-000020`. A drift here means the fixture
#: was replaced -- re-verify before trusting the URL below.
_FIXTURE_ACCESSION = "0000320193-26-000020"
_FIXTURE_DOCUMENT = "aapl-20260627.htm"


def _payload() -> dict:
    return json.loads(_FIXTURE.read_text())


# ---------------------------------------------------------------------------
# 1. The payload shape the locator reads
# ---------------------------------------------------------------------------


def test_the_submissions_arrays_are_nested_under_filings_recent() -> None:
    """The real payload nests them; a top-level read finds nothing (measured: it found 0)."""
    payload = _payload()
    assert "filings" in payload, "the real payload nests the arrays under filings"
    assert "recent" in payload["filings"]
    assert "accessionNumber" in payload["filings"]["recent"]
    assert "primaryDocument" in payload["filings"]["recent"]


def test_the_arrays_are_parallel_and_the_same_length() -> None:
    """A dict of parallel ARRAYS, not a list of objects -- one length for every key."""
    recent = _payload()["filings"]["recent"]
    lengths = {len(v) for v in recent.values() if isinstance(v, list)}
    assert len(lengths) == 1, f"parallel arrays must agree in length, got {lengths}"
    assert lengths == {44}, "the fixture is the 44 10-Q/10-K rows (measured)"


def test_the_fixture_carries_its_own_provenance() -> None:
    """A trimmed projection must say what it was trimmed from, or nobody can re-verify it."""
    prov = _payload()["_provenance"]
    assert "data.sec.gov/submissions/CIK0000320193.json" in prov["source"]
    assert prov["rows"] == 44


# ---------------------------------------------------------------------------
# 2. Picking a filing
# ---------------------------------------------------------------------------


def test_every_filing_row_is_a_complete_document() -> None:
    docs = filings_from_submissions(_payload())
    assert len(docs) == 44
    assert all(d.accession and d.primary_document and d.form for d in docs)


def test_the_form_filter_is_what_keeps_the_rows() -> None:
    """The fixture IS the filtered set: a wider filter must not invent more rows."""
    payload = _payload()
    assert len(filings_from_submissions(payload, DEFAULT_FORMS)) == 44
    assert filings_from_submissions(payload, ("10-Q",)) == [
        d for d in filings_from_submissions(payload) if d.form == "10-Q"
    ]
    assert len(filings_from_submissions(payload, ("8-K",))) == 0


def test_a_row_without_a_document_is_skipped_not_half_built() -> None:
    """An accession with no primaryDocument cannot be opened, so it must not be returned."""
    payload = _payload()
    recent = payload["filings"]["recent"]
    recent["primaryDocument"][0] = ""
    docs = filings_from_submissions(payload)
    assert len(docs) == 43
    assert all(d.primary_document for d in docs)


def test_the_fixtured_filing_is_locatable_by_accession() -> None:
    """The locator must find the very filing the Arelle fixture was frozen from."""
    docs = filings_from_submissions(_payload())
    found = [d for d in docs if d.accession == _FIXTURE_ACCESSION]
    assert len(found) == 1
    assert found[0].primary_document == _FIXTURE_DOCUMENT
    assert found[0].form == "10-Q"


def test_latest_filing_orders_by_filing_date_not_payload_position() -> None:
    """Payload order is documented most-recent-first; sorting is the same answer with a
    reason, and survives SEC changing the order."""
    payload = _payload()
    newest = latest_filing(payload)
    assert newest is not None
    all_docs = filings_from_submissions(payload)
    assert newest.filed_on == max(d.filed_on for d in all_docs)


def test_latest_filing_is_none_when_no_form_matches() -> None:
    assert latest_filing(_payload(), ("S-1",)) is None


# ---------------------------------------------------------------------------
# 3. The archive URL
# ---------------------------------------------------------------------------


def test_the_archive_url_strips_the_accession_dashes() -> None:
    """Measured: the dashed form returns 403, the undashed form returns 200."""
    filing = FilingDoc(
        company_cik="0000320193",
        accession=_FIXTURE_ACCESSION,
        primary_document=_FIXTURE_DOCUMENT,
        form="10-Q",
        filed_on="2026-07-31",
        period_end="2026-06-27",
    )
    url = document_url(filing)
    assert url == (f"{ARCHIVE_HOST}/320193/000032019326000020/{_FIXTURE_DOCUMENT}"), (
        "the accession must lose its dashes"
    )
    assert "-" not in url.rsplit("/", 1)[0].rsplit("/", 1)[-1]


def test_the_cik_in_the_url_is_not_zero_padded() -> None:
    """SEC's archive path uses the plain CIK (`/320193/`), not the 10-digit form."""
    filing = FilingDoc(
        company_cik="0000320193",
        accession="0000320193-26-000020",
        primary_document="aapl-20260627.htm",
        form="10-Q",
        filed_on="",
        period_end="",
    )
    assert "/320193/" in document_url(filing)
    assert "/0000320193/" not in document_url(filing)


def test_a_htm_primary_document_is_inline_xbrl() -> None:
    docs = filings_from_submissions(_payload())
    fixture_doc = next(d for d in docs if d.accession == _FIXTURE_ACCESSION)
    assert fixture_doc.is_inline_xbrl is True


@pytest.mark.parametrize("doc_name", ["filing.txt", "filing.pdf", "form4.xml"])
def test_a_non_htm_document_is_not_inline_xbrl(doc_name: str) -> None:
    filing = FilingDoc(
        company_cik="1",
        accession="1-1",
        primary_document=doc_name,
        form="10-Q",
        filed_on="",
        period_end="",
    )
    assert filing.is_inline_xbrl is False


# ---------------------------------------------------------------------------
# 4. The module boundary: no network, no state
# ---------------------------------------------------------------------------


def test_the_module_holds_no_state_between_calls() -> None:
    """`filings_from_submissions` must be a pure reading of its argument."""
    payload = _payload()
    first = filings_from_submissions(payload)
    second = filings_from_submissions(_payload())
    assert first == second


def test_the_locator_does_not_fetch() -> None:
    """It builds URLs and reads payloads -- the caller fetches. Pinned via the source: no
    `requests`/`urllib` import, so it cannot reach the network behind a caller's back."""
    source = Path("operator1/clients/arelle_filings.py").read_text()
    assert "import requests" not in source
    assert "urllib" not in source


# ---------------------------------------------------------------------------
# 7. Step 5 -- the PIT property the Arelle statement path RELIES on
# ---------------------------------------------------------------------------


def test_filing_day_is_never_earlier_than_the_acceptance_moment() -> None:
    """`filed_on` is SEC's `filingDate` DAY, and the PIT merge aligns on it.

    Measured on the 44-row fixture: `filingDate` is on-or-after the acceptance DATE in
    **44 of 44** rows and strictly later in **20** -- a filing accepted at 22:03Z on the
    1st carries `filingDate` 2024-08-02. That direction is the whole basis of the PIT
    claim: aligning on the day can only DELAY a value, never place it before the moment
    it became public. A row whose `filingDate` precedes its acceptance date would be
    look-ahead, so this is the negative control for it.
    """
    recent = _payload()["filings"]["recent"]
    dates = recent["filingDate"]
    accepted = recent["acceptanceDateTime"]
    assert len(dates) == len(accepted) == 44, "the fixture drifted; re-measure"
    early = [(d, a) for d, a in zip(dates, accepted, strict=True) if a and d < a[:10]]
    assert early == [], f"filingDate precedes the acceptance moment: {early[:3]}"


def test_filing_day_and_the_acceptance_date_are_different_fields() -> None:
    """Pins the docstring claim AND the reason it was written: the two are not the same.

    `us_edgar.py`'s class docstring used to call `filing_date` "the SEC acceptance date",
    which is false for 20 of 44 fixture rows. A caller that "simplifies" `filed_on` to
    `acceptanceDateTime[:10]` would change 20 values, so the difference is asserted
    rather than described.
    """
    recent = _payload()["filings"]["recent"]
    dates = recent["filingDate"]
    accepted = recent["acceptanceDateTime"]
    differing = [i for i in range(len(dates)) if accepted[i] and dates[i] != accepted[i][:10]]
    assert len(differing) == 20, f"measured 20 of 44; now {len(differing)}"
    # The fixtured filing itself: 10:01Z on 2026-07-31, same day -- so the difference is
    # NOT uniform, which is why a single sample cannot stand in for the rule.
    i = recent["accessionNumber"].index(_FIXTURE_ACCESSION)
    assert (dates[i], accepted[i]) == ("2026-07-31", "2026-07-31T10:01:02.000Z")
