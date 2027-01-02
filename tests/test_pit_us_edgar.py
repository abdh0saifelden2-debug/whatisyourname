"""Tests for operator1.clients.us_edgar.USEdgarClient."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd


class TestUSEdgarClient:
    """Tests for operator1.clients.us_edgar.USEdgarClient."""

    def test_import(self):
        from operator1.clients.us_edgar import USEdgarClient, USEdgarError

        assert USEdgarClient is not None
        assert USEdgarError is not None

    def test_instantiation(self, tmp_path):
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(
            user_agent="Test/1.0 (test@example.com)",
            cache_dir=tmp_path / "cache",
        )
        assert client.market_id == "us_sec_edgar"
        assert "US" in client.market_name or "SEC" in client.market_name

    def test_market_id(self, tmp_path):
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(cache_dir=tmp_path / "cache")
        assert client.market_id == "us_sec_edgar"

    def test_get_profile_returns_dict(self, tmp_path):
        """Mock the internal method to avoid network calls."""
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(cache_dir=tmp_path / "cache")
        # Mock the internal _get_edgar_company to avoid edgartools dependency
        mock_company = MagicMock()
        mock_company.name = "APPLE INC"
        mock_company.tickers = ["AAPL"]
        mock_company.cik = 320193
        mock_company.sic = MagicMock()
        mock_company.sic.description = "Electronic Computers"
        mock_company.sic.office = "Technology"

        with patch.object(client, "_get_edgar_company", return_value=mock_company):
            profile = client.get_profile("AAPL")

        assert isinstance(profile, dict)

    def test_get_income_statement_returns_dataframe(self, tmp_path):
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(cache_dir=tmp_path / "cache")
        with patch.object(client, "_fetch_statement_arelle", return_value=pd.DataFrame()):
            result = client.get_income_statement("AAPL")
        assert isinstance(result, pd.DataFrame)

    def test_get_balance_sheet_returns_dataframe(self, tmp_path):
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(cache_dir=tmp_path / "cache")
        with patch.object(client, "_fetch_statement_arelle", return_value=pd.DataFrame()):
            result = client.get_balance_sheet("AAPL")
        assert isinstance(result, pd.DataFrame)

    def test_get_cashflow_statement_returns_dataframe(self, tmp_path):
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(cache_dir=tmp_path / "cache")
        with patch.object(client, "_fetch_statement_arelle", return_value=pd.DataFrame()):
            result = client.get_cashflow_statement("AAPL")
        assert isinstance(result, pd.DataFrame)

    def test_get_quotes_returns_empty_dataframe(self, tmp_path):
        """SEC EDGAR doesn't provide OHLCV data."""
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(cache_dir=tmp_path / "cache")
        result = client.get_quotes("AAPL")
        assert isinstance(result, pd.DataFrame)

    def test_get_executives_returns_list(self, tmp_path):
        from operator1.clients.us_edgar import USEdgarClient

        client = USEdgarClient(cache_dir=tmp_path / "cache")
        result = client.get_executives("AAPL")
        assert isinstance(result, list)


# ---------------------------------------------------------------------------
# XBRL dimensional filtering -- SUPERSEDED by Arelle ingestion (R551)
# ---------------------------------------------------------------------------
# **SUPERSEDED by Arelle ingestion -- commit `R551`.** `_select_consolidated` below is a
# COPY of the `frame` heuristic that lived in the deleted `_fetch_statement_fallback`
# (PART 5 of plans/arelle-us-xbrl-migration-plan.md says to re-derive it, not to keep a
# copy of a rule that no longer exists). Arelle resolves dimensions from the filing
# itself, so the heuristic is unnecessary: the invariant it protected -- a dimensional
# fact must never become the statement total -- is now pinned by
# `tests/test_contracts_arelle_statements.py::test_a_dimensional_fact_is_not_the_total`
# (measured there: only the undimensioned total survives out of two facts).
# The three tests below are KEPT as history and still run against the local copy; they no
# longer describe anything the product does.
#
# The SEC companyfacts JSON flattens every context into one array: a concept's
# units[USD] mixes the consolidated total with segment / product / geography
# facts and carries no dimension metadata. The only reliable signal is the
# `frame` field, which dimensional facts lack. Reading all entries lets segment
# revenue masquerade as total revenue.


def _select_consolidated(entries):
    """SUPERSEDED (R551): a copy of the deleted `_fetch_statement_fallback` rule.

    Kept so the three tests below still express what the heuristic WAS; the live
    invariant is `test_contracts_arelle_statements.py::test_a_dimensional_fact_is_not_the_total`.
    """
    consolidated = [e for e in entries if e.get("frame")]
    candidates = consolidated or entries
    return [e for e in candidates if e.get("form") in ("10-K", "10-Q", "20-F")]


def test_segment_facts_excluded_when_consolidated_present():
    entries = [
        {"val": 383_285_000_000, "form": "10-K", "frame": "CY2023"},  # total
        {"val": 200_583_000_000, "form": "10-K"},  # segment
        {"val": 85_200_000_000, "form": "10-K"},  # segment
    ]
    assert [e["val"] for e in _select_consolidated(entries)] == [383_285_000_000]


def test_dimension_filter_falls_back_when_no_frame_available():
    """Some filers omit `frame`; all entries are then kept (no better signal)."""
    entries = [{"val": 100, "form": "10-K"}, {"val": 200, "form": "10-K"}]
    assert len(_select_consolidated(entries)) == 2


def test_dimension_filter_excludes_non_periodic_forms():
    entries = [
        {"val": 1, "form": "8-K", "frame": "CY2023"},
        {"val": 2, "form": "10-K", "frame": "CY2023"},
    ]
    assert [e["val"] for e in _select_consolidated(entries)] == [2]
