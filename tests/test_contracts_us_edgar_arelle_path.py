"""R550: three-hundred-and-forty-second contract -- the Arelle statement path is WIRED.

Step 4 of `plans/arelle-us-xbrl-migration-plan.md` replaces the edgartools statement path
with Arelle. R549 built the locator (accession -> Inline XBRL document); this pins the path
that uses it, `USEdgarClient._fetch_statement_arelle`, and the dispatch that now calls it
FIRST for all three statements.

What is pinned, and why each assertion exists:

* **the dispatch order** -- Arelle first, then edgartools, then the companyfacts fallback.
  Step 3 is clean (`is_clean` True on CI 53185244610), which is the gate the plan set.
* **the fail-fast guard** -- without `arelle` installed the path must return empty WITHOUT
  a network call. Measured: before the guard the dispatch spent a 163,613-byte submissions
  download and then failed on CIK resolution, on a machine that cannot load Arelle at all.
* **the cache key includes the accession** -- two filings must never overwrite each other's
  document.
* **the non-200 document is a logged miss, not an empty statement** -- a filing that cannot
  be fetched is missing data.
* **the QNames still translate through the ONE `_USGAAP_MAP`** -- no second mapping table.

Arelle is not installed here (hunt hardening H3), so the path is driven through patches at
the two real boundaries (`load_filing`, `requests.get`) rather than a stub of Arelle itself.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from operator1.clients.arelle_filings import FilingDoc

_SUBMISSIONS = (
    Path(__file__).resolve().parent / "fixtures" / "sec" / "submissions_cik0000320193_10qk.json"
)


def _client(tmp_path):
    from operator1.clients.us_edgar import USEdgarClient

    return USEdgarClient(user_agent="Test/1.0 (test@example.com)", cache_dir=tmp_path / "cache")


def _payload() -> dict:
    import json

    return json.loads(_SUBMISSIONS.read_text())


# ---------------------------------------------------------------------------
# 1. The dispatch order -- Arelle is the primary attempt for all three
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "statement"),
    [
        ("get_income_statement", "income"),
        ("get_balance_sheet", "balance"),
        ("get_cashflow_statement", "cashflow"),
    ],
)
def test_the_dispatch_returns_the_arelle_frame(tmp_path, method: str, statement: str) -> None:
    """The statement method is the Arelle path -- R551 deleted the other two."""
    client = _client(tmp_path)
    frame = pd.DataFrame([{"concept": "revenue", "value": 1.0}])
    with patch.object(client, "_fetch_statement_arelle", return_value=frame) as arelle:
        out = getattr(client, method)("AAPL")
    assert arelle.call_args.args[1] == statement
    assert out is frame


@pytest.mark.parametrize(
    "method", ["get_income_statement", "get_balance_sheet", "get_cashflow_statement"]
)
def test_the_older_statement_paths_are_GONE(tmp_path, method: str) -> None:
    """R551: the edgartools + companyfacts paths are deleted, not merely unused.

    This is the Step 4 claim, so it is asserted on the class rather than on a call: a
    reinstated function would bring back a second mapping table and a `frame` heuristic
    Arelle already resolves.
    """
    from operator1.clients.us_edgar import USEdgarClient

    gone = [
        "_fetch_statement_edgartools",
        "_map_edgartools_concept",
        "_map_xbrl_concept",
        "_fetch_statement_fallback",
        "_fetch_companyfacts_direct",
    ]
    present = [n for n in gone if hasattr(USEdgarClient, n)]
    assert present == [], f"the Step 4 deletion is incomplete: {present}"


@pytest.mark.parametrize(
    "method", ["get_income_statement", "get_balance_sheet", "get_cashflow_statement"]
)
def test_an_empty_arelle_frame_is_an_empty_answer(tmp_path, method: str) -> None:
    """With one path there is nothing to fall through to: empty stays empty, no error."""
    client = _client(tmp_path)
    with patch.object(client, "_fetch_statement_arelle", return_value=pd.DataFrame()):
        out = getattr(client, method)("AAPL")
    assert isinstance(out, pd.DataFrame)
    assert out.empty


def test_a_raising_arelle_path_returns_empty_not_an_exception(tmp_path) -> None:
    """A raising path is logged and swallowed -- the caller gets an empty frame."""
    client = _client(tmp_path)
    with patch.object(client, "_fetch_statement_arelle", side_effect=RuntimeError("boom")):
        out = client.get_income_statement("AAPL")
    assert isinstance(out, pd.DataFrame)
    assert out.empty


# ---------------------------------------------------------------------------
# 2. The fail-fast guard -- no network when Arelle is absent
# ---------------------------------------------------------------------------


def test_no_network_call_when_arelle_is_not_installed(tmp_path) -> None:
    """Without `arelle` the path must return empty BEFORE fetching submissions.

    Measured before the guard: the dispatch downloaded the 163,613-byte submissions payload
    and then failed on CIK resolution, on a machine that cannot load Arelle at all.

    `find_spec` is patched rather than relying on Arelle's absence: CI HAS Arelle installed,
    so the guard would not fire there and the assertion would be vacuous (or would need a
    skip, which is not evidence).
    """
    client = _client(tmp_path)
    with (
        patch("operator1.clients.us_edgar.importlib.util.find_spec", return_value=None),
        patch.object(client, "_fetch_submissions") as subs,
    ):
        out = client._fetch_statement_arelle("AAPL", "income")
    assert out.empty
    assert not subs.called, "no submissions fetch when Arelle cannot run"


def test_the_guard_uses_find_spec_not_an_import(tmp_path) -> None:
    """`find_spec` is the right probe: `arelle` is imported lazily inside load_filing, so
    importing the module proves nothing about whether Arelle can run."""
    client = _client(tmp_path)
    with (
        patch("operator1.clients.us_edgar.importlib.util.find_spec", return_value=object()),
        patch.object(client, "_fetch_submissions", side_effect=RuntimeError("reached")),
        pytest.raises(RuntimeError),
    ):
        client._fetch_statement_arelle("AAPL", "income")


# ---------------------------------------------------------------------------
# 3. The document cache -- the accession is in the key
# ---------------------------------------------------------------------------


def test_the_document_cache_key_carries_the_accession(tmp_path) -> None:
    """Two filings must never share a cache file."""
    client = _client(tmp_path)
    one = FilingDoc("0000320193", "0000320193-26-000020", "aapl-20260627.htm", "10-Q", "", "")
    two = FilingDoc("0000320193", "0000320193-25-000079", "aapl-20250927.htm", "10-K", "", "")
    p1 = client._cache_path("AAPL", f"documents/{one.accession}/{one.primary_document}")
    p2 = client._cache_path("AAPL", f"documents/{two.accession}/{two.primary_document}")
    assert p1 != p2
    assert one.accession in str(p1)


def test_a_non_200_document_is_a_logged_miss_not_an_empty_frame(tmp_path) -> None:
    """A filing that cannot be fetched returns None; the caller skips it and says so."""
    client = _client(tmp_path)
    doc = FilingDoc("0000320193", "0000320193-26-000020", "aapl-20260627.htm", "10-Q", "", "")
    resp = MagicMock(status_code=403, content=b"")
    with patch("requests.get", return_value=resp):
        out = client._download_filing_document("AAPL", doc)
    assert out is None


def test_a_fetched_document_is_written_under_its_accession(tmp_path) -> None:
    client = _client(tmp_path)
    doc = FilingDoc("0000320193", "0000320193-26-000020", "aapl-20260627.htm", "10-Q", "", "")
    resp = MagicMock(status_code=200, content=b"<html/>")
    with patch("requests.get", return_value=resp):
        out = client._download_filing_document("AAPL", doc)
    assert out is not None and out.exists()
    assert out.read_bytes() == b"<html/>"
    assert doc.accession in str(out)


def test_a_cached_document_is_not_downloaded_again(tmp_path) -> None:
    """The second call must reuse the file -- no second request."""
    client = _client(tmp_path)
    doc = FilingDoc("0000320193", "0000320193-26-000020", "aapl-20260627.htm", "10-Q", "", "")
    with patch("requests.get", return_value=MagicMock(status_code=200, content=b"x")) as get:
        client._download_filing_document("AAPL", doc)
        client._download_filing_document("AAPL", doc)
    assert get.call_count == 1


# ---------------------------------------------------------------------------
# 4. The submissions payload is fetched once and cached trimmed
# ---------------------------------------------------------------------------


def test_the_submissions_payload_is_cached_trimmed(tmp_path) -> None:
    """The 163,613-byte payload is cached as only `cik`/`name`/`filings.recent`."""
    client = _client(tmp_path)
    with (
        patch.object(client, "_resolve_cik_fallback", return_value="0000320193"),
        patch(
            "requests.get",
            return_value=MagicMock(
                status_code=200,
                raise_for_status=lambda: None,
                json=lambda: _payload(),
            ),
        ),
    ):
        got = client._fetch_submissions("AAPL")

    assert set(got) <= {"cik", "name", "filings"}
    assert "recent" in got["filings"]
    cached = client._read_cache("AAPL", "submissions.json")
    assert cached is not None and "recent" in cached["filings"]


# ---------------------------------------------------------------------------
# 5. statement_rows' frame translates through the ONE canonical map
# ---------------------------------------------------------------------------


def test_the_arelle_frame_translates_through_the_existing_map() -> None:
    """Arelle emits us-gaap QNames; `translate_financials` maps them, no second table."""
    from operator1.clients.canonical_translator import translate_financials

    df = pd.DataFrame(
        [
            {
                "concept": "us-gaap:Revenues",
                "value": 100.0,
                "filing_date": "2026-07-31",
                "report_date": "2026-06-27",
                "period_type": "quarterly",
                "form": "10-Q",
            }
        ]
    )
    out = translate_financials(df, "us_sec_edgar", "income")
    assert not out.empty
    # `translate_financials` writes the mapped name to `canonical_name` and KEEPS `concept`
    # as the raw QName (measured) -- so asserting on `concept` would pass for the wrong
    # reason and never prove the mapping ran.
    assert set(out["canonical_name"]) == {"revenue"}
    assert set(out["concept"]) == {"us-gaap:Revenues"}


# ---------------------------------------------------------------------------
# 6. ONE Arelle pass answers all three statements (the memo)
# ---------------------------------------------------------------------------


def _one_filing_payload() -> dict:
    """A submissions payload with exactly ONE 10-Q in the window."""
    import json

    payload = json.loads(_SUBMISSIONS.read_text())
    recent = payload["filings"]["recent"]
    for k, v in recent.items():
        if isinstance(v, list) and len(v) > 1:
            recent[k] = v[:1]
    return payload


def _fake_statement_rows(*_a, **_k):
    """statement_rows as Arelle really returns it: ALL THREE statements from one model."""
    frame = pd.DataFrame(
        [{"concept": "us-gaap:Revenues", "value": 1.0, "period_type": "quarterly"}]
    )
    return {"income": frame, "balance": frame.copy(), "cashflow": frame.copy()}


def test_one_arelle_pass_answers_all_three_statements(tmp_path) -> None:
    """`statement_rows` gives three statements from ONE model, so load once, not thrice.

    Measured before this: `_fetch_statement_arelle` loaded every filing (7 in the window)
    once PER statement type and threw two of the three frames away, so an income + balance
    + cashflow sequence cost 21 Arelle loads. Each load resolves its own DTS from the
    network on a cold cache.
    """
    client = _client(tmp_path)
    doc_path = tmp_path / "doc.htm"
    doc_path.write_text("<html/>")
    with (
        patch("operator1.clients.us_edgar.importlib.util.find_spec", return_value=object()),
        patch.object(client, "_fetch_submissions", return_value=_one_filing_payload()),
        patch.object(client, "_download_filing_document", return_value=doc_path),
        patch(
            "operator1.clients.arelle_facts.load_filing",
            return_value=object(),
        ) as load,
        patch(
            "operator1.clients.arelle_facts.statement_rows",
            side_effect=_fake_statement_rows,
        ),
    ):
        frames = client._arelle_statement_frames("AAPL")

    assert set(frames) == {"income", "balance", "cashflow"}
    assert load.call_count == 1, "one filing must be loaded ONCE, not once per statement"


def test_the_three_statement_methods_share_ONE_arelle_pass(tmp_path) -> None:
    """Calling the three dispatchers must not triple the Arelle work."""
    client = _client(tmp_path)
    doc_path = tmp_path / "doc.htm"
    doc_path.write_text("<html/>")
    with (
        patch("operator1.clients.us_edgar.importlib.util.find_spec", return_value=object()),
        patch.object(client, "_fetch_submissions", return_value=_one_filing_payload()),
        patch.object(client, "_download_filing_document", return_value=doc_path),
        patch("operator1.clients.arelle_facts.load_filing", return_value=object()) as load,
        patch(
            "operator1.clients.arelle_facts.statement_rows",
            side_effect=_fake_statement_rows,
        ),
        patch.object(client, "_cache_filings"),
        patch(
            "operator1.clients.canonical_translator.translate_financials",
            side_effect=lambda df, _m, _t: df,
        ),
    ):
        for call in (
            client.get_income_statement,
            client.get_balance_sheet,
            client.get_cashflow_statement,
        ):
            call("AAPL")

    assert load.call_count == 1, "the three statements re-loaded Arelle"
