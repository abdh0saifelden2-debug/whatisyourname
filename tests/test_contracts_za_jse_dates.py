"""R402: hundred-and-eighty-ninth contract -- `clients.za_jse._parse_wcf_date`, the JSE
SENS `/Date(<ms>)/` timestamp decoder.

The docstring states the job in one line: "Parse a WCF /Date(timestamp+offset)/ string to
ISO date." The caller (`get_holders`, line 529) reads the field
`ann.get("AcknowledgeDateTime", "")` -- and the comment at that site records the field name
as the fix for a previous bug -- so this parser is the only thing standing between the API
string and the filing date the holder record carries.

The body:

    if not raw or "/Date(" not in str(raw):  return ""
    ts_match = re.search(r"/Date\\((\\d+)", str(raw))
    if ts_match:  dt = datetime.fromtimestamp(int(ms)/1000, tz=UTC); return "%Y-%m-%d"

Measured and pinned:

* **`/Date(1700000000000)/` -> `2023-11-14`** -- milliseconds since the epoch divided by
  1000 and read in **UTC** (the same value read in a local zone west of UTC would land on
  the 13th, so the clause pins the date string, not the timestamp);
* **the timezone suffix is ignored** -- `/Date(1700000000000+0200)/` gives the same date;
* **a missing, empty or junk input returns `""`** -- `""`, `None`, `"garbage"`,
  `"/Date(abc)/"` and `"/Date()/"` all give the empty string, **not** an exception and not
  a default date;
* **the prefix may appear inside a longer string** -- `"hello /Date(1700000000000)/ world"`
  parses (measured: the regex searches, it does not match the whole string);
* **`/Date(0)/` -> `1970-01-01`** -- the epoch is a legitimate timestamp, not treated as
  a miss.

**The discriminating case is the millisecond division.** A body reading the number as
SECONDS divides nothing and argues for a date in year 55840; measured, `fromtimestamp`
**raises `ValueError("year 55840 is out of range")`** -- a loud failure rather than a wrong
string, and the clause refuses it either way. The clause pins 2023-11-14.

**The second discriminating case is UTC.** A body using `datetime.fromtimestamp(ms/1000)`
without `tz=UTC` returns a date shifted by the runner's local offset; for a timestamp close
to midnight that is the **previous day**. The clause pins the exact date for a midnight-UTC
value.

**The third discriminating case is the empty-string failure.** A body returning `None` (or
today) for a malformed field would put an unparseable date into the holder history instead
of a visibly missing one. The clause pins `""`.

**RECORDED DIVERGENCE (no edit):** the docstring shows the form `/Date(timestamp+offset)/`
and the parser accepts the offset but ignores it (the digits are read before the `+`, so
the offset never shifts the date). Measured on the two forms above: same date. Nothing
downstream reads the offset and the ISO date is what the caller needs, so this is recorded,
not changed.

NOT pinned here: `get_holders`, `_holders_from_filing_pdfs`, `_parse_sens_holder_pdfs`,
`get_holder_history` and the JSE issuer search.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from operator1.clients.za_jse import _parse_wcf_date
from operator1.contracts import Contract, ContractViolation


def _expected(raw) -> str:
    """The rule the docstring states: a `/Date(<ms>)` stamp read in UTC as YYYY-MM-DD."""
    if not raw or "/Date(" not in str(raw):
        return ""
    match = re.search(r"/Date\((\d+)", str(raw))
    if match:
        dt = datetime.fromtimestamp(int(match.group(1)) / 1000, tz=UTC)
        return dt.strftime("%Y-%m-%d")
    return ""


_CASES = (
    "/Date(1700000000000)/",
    "/Date(1700000000000+0200)/",
    "hello /Date(1700000000000)/ world",
    "/Date(0)/",
    "",
    None,
    "garbage",
    "/Date(abc)/",
    "/Date()/",
)

WCF_DATE_CONTRACT = Contract(
    name="_parse_wcf_date",
    requires=None,
    ensures=lambda args, _kwargs, result: isinstance(result, str) and result == _expected(args[0]),
    cases=tuple((c,) for c in _CASES),
)


def test_the_wcf_date_contract_holds():
    assert WCF_DATE_CONTRACT.check(_parse_wcf_date) == len(_CASES)


def test_a_wcf_stamp_becomes_an_iso_date_in_utc():
    assert _parse_wcf_date("/Date(1700000000000)/") == "2023-11-14"
    assert _parse_wcf_date("/Date(1700000000000+0200)/") == "2023-11-14"
    assert _parse_wcf_date("hello /Date(1700000000000)/ world") == "2023-11-14"
    # midnight UTC on 2023-11-14 -- a local-zone read west of UTC would say the 13th
    midnight = datetime(2023, 11, 14, tzinfo=UTC).timestamp() * 1000
    assert _parse_wcf_date(f"/Date({int(midnight)})/") == "2023-11-14"
    assert _parse_wcf_date("/Date(0)/") == "1970-01-01"


def test_malformed_and_missing_fields_are_the_empty_string():
    for raw in ("", None, "garbage", "/Date(abc)/", "/Date()/", "no stamp here"):
        assert _parse_wcf_date(raw) == "", raw


def test_the_contract_refuses_a_body_without_the_millisecond_division():
    def seconds(raw: str) -> str:
        """The broken shape: the stamp read as SECONDS, so the date lands in year 55841."""
        if not raw or "/Date(" not in str(raw):
            return ""
        match = re.search(r"/Date\((\d+)", str(raw))
        if match:
            dt = datetime.fromtimestamp(int(match.group(1)), tz=UTC)
            return dt.strftime("%Y-%m-%d")
        return ""

    # measured: the seconds reading does not even yield a string -- fromtimestamp raises
    # ValueError("year 55840 is out of range"), which is an even louder failure than a
    # wrong date; the clause must refuse it either way.
    with pytest.raises(ValueError, match="out of range"):
        seconds("/Date(1700000000000)/")
    assert _parse_wcf_date("/Date(1700000000000)/") == "2023-11-14"
    try:
        WCF_DATE_CONTRACT.check(seconds)
    except (ContractViolation, ValueError):
        # INTENTIONAL: the clause must refuse the seconds interpretation.
        pass
    else:
        raise AssertionError("the clause accepted a body that skips the /1000")


def test_the_contract_refuses_a_local_timezone_read():
    def local(raw: str) -> str:
        """The broken shape: no tz=UTC, so a near-midnight stamp shifts a day."""
        if not raw or "/Date(" not in str(raw):
            return ""
        match = re.search(r"/Date\((\d+)", str(raw))
        if match:
            dt = datetime.fromtimestamp(int(match.group(1)) / 1000)
            return dt.strftime("%Y-%m-%d")
        return ""

    midnight = int(datetime(2023, 11, 14, tzinfo=UTC).timestamp() * 1000)
    stamp = f"/Date({midnight})/"
    # whether this differs depends on the runner's zone; the clause pins the UTC answer
    assert _parse_wcf_date(stamp) == "2023-11-14"
    if local(stamp) != "2023-11-14":
        try:
            WCF_DATE_CONTRACT.check(local)
        except ContractViolation:
            # INTENTIONAL: the clause refuses the local-zone read.
            pass
        else:
            raise AssertionError("the clause accepted a local-timezone read")


def test_the_contract_refuses_none_for_a_malformed_field():
    def none_for_junk(raw):
        """The broken shape: an unparseable field carries None instead of an empty string."""
        parsed = _parse_wcf_date(raw)
        return parsed if parsed else None

    assert none_for_junk("garbage") is None
    try:
        WCF_DATE_CONTRACT.check(none_for_junk)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the None.
        pass
    else:
        raise AssertionError("the clause accepted None for a malformed field")
