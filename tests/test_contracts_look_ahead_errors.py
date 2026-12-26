"""R308: seventy-third contract -- the look-ahead error family.

Two classes in two modules, and the pairing is the point:

* `types.LookAheadError(entity, statement, day, report_date)` -- "Raised when a financial
  statement leaks future data into a past day." Measured: it stores all four as
  attributes and its message reads
  `"Look-ahead violation for <entity>: <statement> report_date <report_date> applied to
  day <day>"`. It descends from `LeakageRoot` (R272's error root), so `except
  Operator1Error` catches it.
* `data_quality.LookAheadBatchError(details)` -- "Raised when multiple look-ahead
  violations are detected during quality audit." Measured: it is a `LookAheadError`
  SUBCLASS (so `except LookAheadError` catches a batch too -- which is what
  `run_full_quality_audit`'s re-raise relies on, R303), it stores the `details` list, and
  it calls `Exception.__init__` directly so the message is
  `"Look-ahead violations found: <entity>:<column> day=... report_date=..."`.

The discriminating case is the SUBCLASS relationship: a batch error that did not descend
from `LookAheadError` would slip past `except LookAheadError: raise` in the audit -- the
guard R303 relies on.
"""

from __future__ import annotations

from operator1.errors import Operator1Error
from operator1.quality.data_quality import LookAheadBatchError
from operator1.types import LookAheadError

_DETAILS = [
    {
        "entity": "US1",
        "column": "income_report_date",
        "day": "2024-01-02",
        "report_date": "2024-01-05",
    }
]


def _ensures_look_ahead(args, _kwargs, result) -> bool:
    """The message names the entity, statement, day and report date."""
    entity, statement, day, report_date = args
    if not isinstance(result, str):
        return False
    return (
        entity in result
        and statement in result
        and day in result
        and report_date in result
        and result.startswith("Look-ahead violation for ")
    )


def _make(*args) -> str:
    return str(LookAheadError(*args))


def test_the_look_ahead_contract_holds():
    assert _ensures_look_ahead(
        ("US1", "income", "2024-01-02", "2024-01-05"),
        {},
        _make("US1", "income", "2024-01-02", "2024-01-05"),
    )


def test_the_message_names_all_four_fields():
    msg = _make("US1", "income", "2024-01-02", "2024-01-05")
    assert msg == (
        "Look-ahead violation for US1: income report_date 2024-01-05 applied to day 2024-01-02"
    ), msg


def test_the_four_fields_are_attributes():
    e = LookAheadError("US1", "income", "2024-01-02", "2024-01-05")
    assert (e.entity, e.statement, e.day, e.report_date) == (
        "US1",
        "income",
        "2024-01-02",
        "2024-01-05",
    )


def test_it_is_catchable_as_the_package_error():
    """Descends from `LeakageRoot` -> `Operator1Error` (R272's root)."""
    assert isinstance(LookAheadError("e", "s", "d", "r"), Operator1Error)


def test_the_batch_error_is_a_look_ahead_error_subclass():
    """The discriminating case: R303's `except LookAheadError: raise` needs this."""
    assert issubclass(LookAheadBatchError, LookAheadError)
    err = LookAheadBatchError(_DETAILS)
    assert isinstance(err, LookAheadError)
    assert isinstance(err, Operator1Error)


def test_the_batch_error_message_lists_each_detail():
    err = LookAheadBatchError(_DETAILS)
    msg = str(err)
    assert msg.startswith("Look-ahead violations found: "), msg
    assert "US1:income_report_date day=2024-01-02 report_date=2024-01-05" in msg, msg


def test_the_batch_error_stores_its_details():
    err = LookAheadBatchError(_DETAILS)
    assert err.details == _DETAILS


def test_the_batch_error_accepts_an_empty_details_list():
    err = LookAheadBatchError([])
    assert str(err) == "Look-ahead violations found: ", str(err)


def test_the_contract_refuses_two_broken_bodies():
    def message_drops_the_day(entity, statement, day, report_date) -> str:
        """The day is what makes it a violation; dropping it hides the evidence."""
        return f"Look-ahead violation for {entity}: {statement} report_date {report_date}"

    def message_drops_the_entity(entity, statement, day, report_date) -> str:
        return f"Look-ahead violation: {statement} {day} {report_date}"

    for broken in (message_drops_the_day, message_drops_the_entity):
        got = broken("US1", "income", "2024-01-02", "2024-01-05")
        assert (
            _ensures_look_ahead(("US1", "income", "2024-01-02", "2024-01-05"), {}, got) is False
        ), f"the clause accepted a broken body: {broken.__name__}"


def test_the_clause_holds_for_a_second_entity():
    """A second entity through the same rule, by hand (the clause takes the four fields)."""
    args = ("JP2", "balance", "2023-12-31", "2024-02-01")
    assert _ensures_look_ahead(args, {}, _make(*args))
    assert "JP2" in _make(*args) and "balance" in _make(*args)
