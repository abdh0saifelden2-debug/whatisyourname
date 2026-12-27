"""main.py duplicated the coverage writer and dropped three computed fields (R179).

`run_estimation` returns an `EstimationCoverage` and `main.py` used to write
`estimation_coverage.json` with an **inline 2-key dict** (`coverage_before`,
`coverage_after`), duplicating the body of `save_estimation_coverage`
(`estimator.py:1208`) which uses `coverage.to_dict()`.

Measured divergence:

    to_dict()            -> 5 keys: pass1_fills, pass2_estimates, coverage_before,
                            coverage_after (rounded to 4dp), coverage_per_tier
    main.py inline copy  -> 2 keys, unrounded

The file on disk had exactly the 2 keys, so `pass1_fills`, `pass2_estimates` and
`coverage_per_tier` were computed and then dropped at the serialisation boundary.

The reader exists: `profile_builder.py` loads that path into the profile's REQUIRED
`estimation` section, so the report printed its "two-pass estimation" sentence with no
numbers behind it.

Fixed by calling the canonical helper from `main.py` (passing `output_path=` to keep
the `--output-dir` path). These tests pin both halves.
"""

from __future__ import annotations

import ast
import json
import pathlib

_REPO = pathlib.Path(__file__).resolve().parents[1]
_MAIN = _REPO / "main.py"
_ESTIMATOR = _REPO / "operator1" / "estimation" / "estimator.py"

_TO_DICT_KEYS = {
    "pass1_fills",
    "pass2_estimates",
    "coverage_before",
    "coverage_after",
    "coverage_per_tier",
}


def test_the_canonical_helper_writes_every_computed_field(tmp_path):
    """The 5 keys `to_dict()` produces must reach the file."""
    from operator1.estimation.estimator import EstimationCoverage, save_estimation_coverage

    cov = EstimationCoverage()
    cov.pass1_fills = {"close": 3}
    cov.pass2_estimates = {"close": 2}
    cov.coverage_before = {"close": 0.5}
    cov.coverage_after = {"close": 0.9}
    cov.coverage_per_tier = {"tier1": {"close": 0.9}}

    path = save_estimation_coverage(cov, output_path=str(tmp_path / "coverage.json"))
    written = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))

    assert set(written) == _TO_DICT_KEYS, (
        f"the coverage file lost fields: {_TO_DICT_KEYS - set(written)}"
    )


def test_main_delegates_to_the_canonical_helper():
    """No inline dict: the serialisation rule has ONE implementation.

    Checked on the AST so a comment cannot satisfy it.
    """
    tree = ast.parse(_MAIN.read_text(encoding="utf-8"))
    calls = [
        ast.unparse(node.func)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    ]
    assert "save_estimation_coverage" in calls, (
        "main.py no longer calls save_estimation_coverage -- did the inline copy come back?"
    )


def test_main_has_no_inline_coverage_before_dict():
    """The specific duplicate shape: a dict literal with the two coverage keys."""
    tree = ast.parse(_MAIN.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
            if {"coverage_before", "coverage_after"} <= keys and len(keys) <= 3:
                raise AssertionError(
                    f"main.py:{node.lineno} still builds the truncated coverage dict inline"
                )


def test_the_helper_still_takes_an_output_path_override():
    """main.py passes `--output-dir`; the helper must accept it (it does, via output_path)."""
    import inspect

    from operator1.estimation import estimator

    sig = inspect.signature(estimator.save_estimation_coverage)
    assert "output_path" in sig.parameters, (
        "the helper lost output_path, so main.py cannot keep the --output-dir path"
    )
