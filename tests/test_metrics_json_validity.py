"""The score files must be real JSON, not Python's NaN dialect.

``json.dumps`` writes bare ``NaN``/``Infinity`` unless told not to. Python's own
``json.load`` and ``jq`` accept those tokens, so the defect is invisible to the
tools we happen to use -- but they are **not** valid JSON. A browser's
``JSON.parse()`` throws, so the dashboard cannot read
``cache/prediction_metrics.json``, and neither can any strict consumer.

Measured on the committed file before the fix: 15 bare ``NaN`` tokens, and a
strict JSON parse failed with ``non-standard token: NaN``.

The report carries these values *by design* -- "nan when the sample is too small"
is the documented policy, and it is the right policy. The bug is only in how it is
encoded: ``None`` says "not computable" in valid JSON, whereas ``NaN`` says the
same thing in a dialect nothing else speaks.
"""

from __future__ import annotations

import json
import math

import pytest

from operator1.monitoring.prediction_ledger import json_safe

_STRICT = {"parse_constant": lambda token: (_ for _ in ()).throw(ValueError(token))}


def _strict_dumps(value) -> str:
    """Serialise, then prove a strict parser accepts the result."""
    text = json.dumps(value)
    json.loads(text, **_STRICT)  # raises on NaN / Infinity / -Infinity
    return text


# ---------------------------------------------------------------------------
# The defect


def test_nan_would_be_written_without_the_guard():
    """Negative control: prove the problem exists, so the fix is not vacuous."""
    with pytest.raises(ValueError, match="NaN"):
        _strict_dumps({"mae": float("nan")})


def test_null_is_the_valid_encoding_of_not_computable():
    text = _strict_dumps(json_safe({"mae": float("nan")}))
    assert json.loads(text) == {"mae": None}


# ---------------------------------------------------------------------------
# Every non-finite form is handled


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_all_non_finite_forms_become_none(bad):
    assert json_safe({"v": bad}) == {"v": None}


def test_finite_floats_are_untouched():
    for good in (0.0, -0.0, 1.5, -2.25, 1e300, 1e-300):
        assert json_safe(good) == good


def test_integers_and_zeros_are_not_confused_with_missing():
    """The whole point of None over 0: a real zero must survive as a zero."""
    assert json_safe({"coverage": 0, "n": 0}) == {"coverage": 0, "n": 0}
    assert json_safe({"coverage": 0})["coverage"] is not None


# ---------------------------------------------------------------------------
# It recurses through the real report shapes


def test_nested_report_dicts_are_cleaned():
    report = {
        "n_scored": 11,
        "overall": {"mae": float("nan"), "coverage": 0.727},
        "by_horizon": {"1d": {"hit_rate": float("nan"), "mean_width": 28.6}},
        "cross_sectional": {"1d": {"mean_rank_ic": float("nan"), "monotonic": None}},
    }
    cleaned = json_safe(report)
    _strict_dumps(cleaned)
    assert cleaned["overall"]["mae"] is None
    assert cleaned["overall"]["coverage"] == 0.727
    assert cleaned["by_horizon"]["1d"]["mean_width"] == 28.6
    assert cleaned["cross_sectional"]["1d"]["mean_rank_ic"] is None


def test_lists_and_tuples_are_cleaned():
    cleaned = json_safe({"xs": [1.0, float("nan"), 3.0], "ys": (float("inf"), 2.0)})
    _strict_dumps(cleaned)
    assert cleaned["xs"] == [1.0, None, 3.0]
    assert cleaned["ys"] == [None, 2.0]


def test_strings_that_look_like_nan_are_left_alone():
    """Only real float NaN is a problem; the literal string is valid JSON."""
    cleaned = json_safe({"note": "nan", "method": "NaN"})
    assert cleaned == {"note": "nan", "method": "NaN"}
    _strict_dumps(cleaned)


def test_non_float_objects_pass_through_for_json_default():
    """Dates and numpy scalars are handled by ``default=str``, not here."""
    import datetime as dt

    stamp = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    assert json_safe({"at": stamp})["at"] is stamp  # untouched; default=str covers it


def test_deeply_nested_is_fully_cleaned():
    value = {"a": {"b": {"c": {"d": [float("nan")]}}}}
    _strict_dumps(json_safe(value))
    assert value["a"]["b"]["c"]["d"][0] != value["a"]["b"]["c"]["d"][0]  # still NaN


# ---------------------------------------------------------------------------
# End to end on the report shape the scorer writes


def test_a_summarised_report_serialises_strictly():
    """Build a report through the real summariser and prove it round-trips."""
    from operator1.monitoring import prediction_ledger as pl

    rows = [
        {
            "point": 10.0,
            "lower": 9.0,
            "upper": 11.0,
            "realised": 10.5,
            "horizon": "1d",
            "variable": "close",
        }
    ]
    report = pl.summarise(rows)
    text = _strict_dumps(pl.json_safe(report))
    reloaded = json.loads(text)
    assert isinstance(reloaded, dict)
    assert reloaded.get("n_scored") == 1


def test_math_isfinite_is_the_criterion_not_equality():
    """``nan != nan``; a naive equality check would miss it. This is why isfinite."""
    assert math.isfinite(1.0) and not math.isfinite(float("nan"))
    assert json_safe(float("nan")) is None
