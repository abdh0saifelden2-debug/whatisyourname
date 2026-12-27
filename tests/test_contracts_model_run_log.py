"""R273: thirty-ninth contract -- `model_run_log.summarise`, the per-model aggregation.

The docstring: "Aggregate *runs* (or the recorded file) into per-model figures. Answers
the questions the log lines could not: which models failed, how many attempts each got,
and how long each took."

Measured rules the clause pins:

* top level: `n_records` = number of dict rows, `n_models` = distinct model names,
  `n_failures` = rows with `ok` false (the default is `ok: True` when absent);
* per model: `attempts` counts rows, `failures` counts the not-ok ones,
  `seconds_total` / `seconds_n` sum only numeric `seconds`, and **`seconds_mean` is
  `None` when no numeric seconds were seen** (not a ZeroDivisionError, not 0.0);
* `errors` keeps at most **5** messages, each **truncated to 160 chars**;
* non-dict rows are ignored, and an empty input gives zeroes with an empty `by_model`.

The discriminating case is the no-seconds model: a body dividing by `seconds_n` without
the guard would raise; one returning 0.0 would claim a model took zero seconds.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.model_run_log import summarise

_RUNS = [
    {"model": "m1", "ok": True, "seconds": 1.0},
    {"model": "m1", "ok": False, "seconds": 2.0, "error": "boom"},
    {"model": "m2", "ok": True},
]


def _ensures_summarise(args, _kwargs, result) -> bool:
    if not isinstance(result, dict):
        return False
    if not {"n_records", "n_models", "n_failures", "by_model"} <= set(result):
        return False
    runs = args[0] if args and args[0] is not None else None
    if runs is not None:
        rows = [r for r in runs if isinstance(r, dict)]
        if result["n_records"] != len(rows):
            return False
        if result["n_models"] != len({str(r.get("model", "unknown")) for r in rows}):
            return False
        if result["n_failures"] != sum(1 for r in rows if not r.get("ok", True)):
            return False
    # per-model shape: a mean is None exactly when no numeric seconds were counted
    for b in result["by_model"].values():
        if b.get("seconds_n") and b.get("seconds_mean") is None:
            return False
        if not b.get("seconds_n") and b.get("seconds_mean") is not None:
            return False
        if len(b.get("errors", [])) > 5:
            return False
        if any(len(e) > 160 for e in b.get("errors", [])):
            return False
    return True


SUMMARISE_CONTRACT = Contract(
    name="summarise",
    requires=None,
    ensures=_ensures_summarise,
    cases=(
        (_RUNS,),
        ([],),
    ),
)


def test_the_summarise_contract_holds():
    assert SUMMARISE_CONTRACT.check(summarise) == len(SUMMARISE_CONTRACT.cases)


def test_the_totals_are_counted_from_the_rows():
    s = summarise(_RUNS)
    assert s["n_records"] == 3
    assert s["n_models"] == 2
    assert s["n_failures"] == 1


def test_a_model_with_no_timing_gets_a_none_mean_not_a_zero():
    s = summarise(_RUNS)
    assert s["by_model"]["m2"]["seconds_mean"] is None
    assert s["by_model"]["m2"]["seconds_n"] == 0


def test_a_model_with_timing_gets_a_rounded_mean():
    s = summarise(_RUNS)
    m1 = s["by_model"]["m1"]
    assert m1["attempts"] == 2
    assert m1["failures"] == 1
    assert m1["seconds_total"] == 3.0
    assert m1["seconds_n"] == 2
    assert m1["seconds_mean"] == 1.5


def test_errors_are_capped_at_five_and_truncated_to_160_chars():
    many = [{"model": "m", "ok": False, "error": "x" * 300} for _ in range(10)]
    s = summarise(many)
    errors = s["by_model"]["m"]["errors"]
    assert len(errors) == 5, len(errors)
    assert all(len(e) == 160 for e in errors), [len(e) for e in errors]


def test_non_dict_rows_are_ignored():
    s = summarise([{"model": "m", "ok": True}, "not a dict", None, 3])
    assert s["n_records"] == 1
    assert s["n_models"] == 1


def test_an_empty_input_gives_zeroes():
    assert summarise([]) == {
        "n_records": 0,
        "n_models": 0,
        "n_failures": 0,
        "by_model": {},
    }


def test_a_missing_ok_field_counts_as_success():
    """`r.get("ok", True)`: an absent ok is not a failure."""
    s = summarise([{"model": "m", "seconds": 1.0}])
    assert s["n_failures"] == 0
    assert s["by_model"]["m"]["failures"] == 0


def test_the_contract_refuses_two_broken_bodies():
    def zero_mean_instead_of_none(runs=None):
        """A model with no timing reports 0.0 seconds."""
        s = summarise(runs)
        for b in s["by_model"].values():
            if b["seconds_mean"] is None:
                b["seconds_mean"] = 0.0
        return s

    def uncapped_errors(runs=None):
        """Keeps every error message: unbounded growth."""
        s = summarise(runs)
        for b in s["by_model"].values():
            b["errors"] = ["e"] * 50
        return s

    for broken in (zero_mean_instead_of_none, uncapped_errors):
        try:
            SUMMARISE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(summarise, SUMMARISE_CONTRACT)
    s = wrapped(_RUNS)
    assert s["n_models"] == 2
    assert getattr(wrapped, "__wrapped__", None) is summarise
