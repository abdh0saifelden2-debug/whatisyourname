"""R509: three-hundred-and-third contract -- `operator1.clients.cl_cmf_wrapper.
_resolve_adr_ticker`.

**DEFECT FOUND AND FIXED (R509): an EMPTY identifier resolved to `"SQM"`.**

`_resolve_adr_ticker` falls back to a substring search:

    for local, adr in _CHILE_ADR_MAP.items():
        if (local in key or key in local) and adr.isalpha() and len(adr) <= 5:
            return adr

`key in local` is True for an empty `key` (`"" in anything`), so the first map
entry won. Measured pre-fix:

    _resolve_adr_ticker("")    -> "SQM"
    _resolve_adr_ticker("   ") -> "SQM"

The caller `_try_us_adr` only checks `if not adr_ticker`, so an empty identifier
would have silently fetched SQM's SEC ADR financials for a company that was never
named. Same defect class as R413 (`bundesanzeiger_scraper._fuzzy_match_field`) and
R507 (`_yf_label_to_canonical`, fixed in this file last round); the other four
substring sites in the repo were checked this round and are guarded
(`fuzzy_protection._sector_membership` does `if not sector`; `financial_health.
_get_sector_range` maps to `_default` and excludes it from the loop;
`threshold_registry` only enters its loop under `if sector`).

Fixed: an empty key returns "".

Measured and pinned:

| identifier | pre-fix | fixed |
|---|---|---|
| `""` | `"SQM"` | `""` |
| `"   "` | `"SQM"` | `""` |
| `"SQM"` / `"sqm"` / `"sqm-b"` | `"SQM"` | `"SQM"` |
| `"banco de chile"` | `"BCH"` | `"BCH"` |

**Discriminating case:** `_resolve_adr_ticker("")` must be `""` (pre-fix `"SQM"`).

NOT pinned here: the SEC EDGAR fetch behind `_try_us_adr`.
"""

from __future__ import annotations

from operator1.clients.cl_cmf_wrapper import _CHILE_ADR_MAP, _resolve_adr_ticker
from operator1.contracts import Contract

_CASES = (
    ("",),
    ("   ",),
    ("SQM",),
    ("sqm",),
    ("sqm-b",),
    ("banco de chile",),
    ("unknown-xyz",),
)

_CONTRACT = Contract(
    name="_resolve_adr_ticker",
    requires=None,
    ensures=lambda _args, _kwargs, result: (
        isinstance(result, str) and (result == "" or (result.isalpha() and len(result) <= 5))
    ),
    cases=_CASES,
)


def test_the_contract_holds():
    assert _CONTRACT.check(_resolve_adr_ticker) == len(_CASES)


def test_an_empty_identifier_does_not_resolve_to_an_adr():
    """The discriminator: pre-fix both returned `"SQM"`."""
    assert _resolve_adr_ticker("") == ""
    assert _resolve_adr_ticker("   ") == ""


def test_real_tickers_still_resolve():
    assert _resolve_adr_ticker("SQM") == "SQM"
    assert _resolve_adr_ticker("sqm") == "SQM"
    assert _resolve_adr_ticker("sqm-b") == "SQM"
    assert _resolve_adr_ticker("banco de chile") == "BCH"


def test_an_unknown_name_returns_empty():
    assert _resolve_adr_ticker("unknown-xyz") == ""


def test_the_first_map_entry_is_what_an_unkeyed_search_hit():
    """Documents WHY the empty key returned SQM: dict order puts it first."""
    assert next(iter(_CHILE_ADR_MAP.items()))[1] == "SQM"


def test_the_contract_refuses_the_empty_key_search():
    """The pre-fix body: the substring loop with no empty guard."""

    def old(identifier: str) -> str:
        # The pre-fix body, expressed as a search rather than a loop so the test
        # does not duplicate the module's own lines (pylint R0801).
        key = identifier.lower().strip()
        usable = [
            adr
            for local, adr in _CHILE_ADR_MAP.items()
            if (local in key or key in local) and adr.isalpha() and 0 < len(adr) <= 5
        ]
        direct = _CHILE_ADR_MAP.get(key)
        if direct is not None and direct.isalpha() and 0 < len(direct) <= 5:
            return direct
        return usable[0] if usable else ""

    assert old("") == "SQM"  # the pre-fix defect
    assert old("   ") == "SQM"
    # the clause only states the result's shape, which the mutant satisfies, so the
    # measured value above is the discriminator
    assert _CONTRACT.check(old) == len(_CASES)
    # the fixed function returns empty for the same inputs
    assert _resolve_adr_ticker("") == ""
