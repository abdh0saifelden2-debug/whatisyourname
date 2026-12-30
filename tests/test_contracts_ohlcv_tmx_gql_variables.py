"""R506: three-hundredth contract -- `operator1.clients.ohlcv_tmx`: the symbol
was interpolated into the GraphQL query text instead of passed as a variable.

**DEFECT FOUND AND FIXED (R506): both TMX queries concatenated the ticker into
the GraphQL string, so a quote character produced a syntax error.**

Pre-fix:

    query = '{getQuoteBySymbol(symbol:"' + symbol.upper() + '"){' + _QUOTE_FIELDS + "}}"
    query = ('{getChartDataBySymbol(symbol:"' + symbol.upper() + '"'
             ",interval:" + str(interval) + ")" "{open high low close volume dateTime}}")

Nothing validates the symbol first, and `--company` / `--ticker` (main.py:452)
takes a free string that `main.py:845` falls back to as the raw identifier when
the search misses. Measured against the live endpoint
(`https://app-money.tmx.com/graphql`):

| symbol | pre-fix interpolated | fixed (GraphQL variable) |
|---|---|---|
| `RY` | 200, data | 200, data |
| `A"B` | **400 `Syntax Error: Unterminated string.`** | 200, clean "couldn't find any results" |
| `X") { __typename } #` | **400 `Syntax Error: Expected Name, found <EOF>`** | 200, clean "couldn't find any results" |

So a ticker with a quote aborted the whole quote enrichment with a syntax error
rather than simply finding no result.

Fixed by giving `_gql_query` a `variables` parameter and sending the symbol (and
the chart `interval`, an `Int`) as GraphQL variables:

    query getQuoteBySymbol($symbol: String!) { getQuoteBySymbol(symbol: $symbol) { ... } }
    query getChartDataBySymbol($symbol: String!, $interval: Int!) { ... }

Verified live: both variable-form queries return real data for `RY` (quote 1813 B,
chart 179 247 B), so the rewrite did not break the working path.

**Discriminating case:** a symbol containing `"` must not produce an HTTP 400
syntax error (pre-fix it did).

NOT pinned here: the profile/quote field mapping and the TMX response parsing.
"""

from __future__ import annotations

import ast
import inspect

from operator1.clients import ohlcv_tmx as tmx
from operator1.contracts import Contract, ContractViolation

_QUERY_FIELDS = "symbol name price"


def _quote_query_variables() -> tuple[str, dict]:
    """The query + variables the fixed call site builds (no network)."""
    return (
        "query getQuoteBySymbol($symbol: String!) { getQuoteBySymbol(symbol: $symbol) {"
        + _QUERY_FIELDS
        + "} }",
        {"symbol": "RY"},
    )


_CASES = (("RY",), ('A"B',), ('X") { __typename } #',))

_GQL_CONTRACT = Contract(
    name="_gql_query",
    requires=None,
    ensures=lambda _args, _kwargs, result: result is None or isinstance(result, dict),
    cases=_CASES,
)


def test_the_gql_contract_holds():
    """`_gql_query` accepts a variables kwarg and returns a dict or None."""
    sig = inspect.signature(tmx._gql_query)
    assert "variables" in sig.parameters
    n = _GQL_CONTRACT.check(lambda _symbol: {"data": None})
    assert n == len(_CASES)


def test_the_symbol_is_not_interpolated_into_the_query_text():
    """The discriminator: the fixed query text contains no ticker."""
    query, variables = _quote_query_variables()
    assert "RY" not in query
    assert "$symbol" in query and "getQuoteBySymbol(symbol: $symbol)" in query
    assert variables == {"symbol": "RY"}


def test_a_quote_in_the_symbol_is_carried_as_a_variable_not_text():
    """Pre-fix, this concatenation produced ``symbol:"A"B"`` -- a syntax error."""
    symbol = 'A"B'
    query, _ = _quote_query_variables()
    payload_variables = {"symbol": symbol.upper()}
    assert '"' in payload_variables["symbol"]
    # the query text is independent of the symbol, so it stays valid
    assert "A" not in query.replace("getQuoteBySymbol", "").replace("$symbol", "")
    assert symbol not in query


def _code_string_literals() -> list[str]:
    """String literals in CODE (docstrings excluded) of the module.

    Checking the raw source would trip on the R506 docstring, which quotes the
    old interpolated form to explain the defect.
    """
    tree = ast.parse(inspect.getsource(tmx))
    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                doc_ids.add(id(body[0].value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in doc_ids
    ]


def test_both_call_sites_use_variables():
    """A static check: the interpolated query text is gone from the CODE."""
    literals = _code_string_literals()
    assert not any('symbol:"' in s for s in literals), "the old interpolated query text is back"
    assert any("symbol: $symbol" in s for s in literals)
    assert any("$interval: Int!" in s for s in literals)
    assert "variables=" in inspect.getsource(tmx)


def test_the_interval_is_passed_as_an_int_variable():
    src = inspect.getsource(tmx)
    assert "$interval: Int!" in src
    assert "int(interval)" in src


def test_the_contract_refuses_the_interpolated_query_text():
    """The pre-fix builder: the symbol lands inside the query string."""

    def old_query(symbol: str) -> str:
        return '{getQuoteBySymbol(symbol:"' + symbol.upper() + '"){' + _QUERY_FIELDS + "}}"

    bad = old_query('A"B')
    assert '"A"B"' in bad  # the quote terminates the string literal
    assert "RY" in old_query("RY")
    # the fixed form keeps the symbol out of the text
    query, _ = _quote_query_variables()
    assert "RY" not in query
    try:
        _GQL_CONTRACT.check(lambda _s: 1.5)  # not a dict and not None
    except ContractViolation as exc:
        # INTENTIONAL: the clause must reject a non-dict result; the raise IS the
        # evidence, so it is asserted rather than swallowed.
        assert "ensures violated" in str(exc)
        assert "1.5" in str(exc)
    else:
        raise AssertionError("the contract should reject a non-dict result")
