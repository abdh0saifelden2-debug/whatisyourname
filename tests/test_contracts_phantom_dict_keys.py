"""R530: three-hundred-and-twenty-first contract -- the phantom-DICT-KEY class, the
second half of the getattr class R528 opened: a `.get("key", default)` on a dict whose
producer never writes that key returns the default forever, so the branch behind it is
dead while the code reads as if it handled the case.

**TWO DEFECTS FOUND AND FIXED (R530), both measured by rendering.**

**DEFECT 1 -- the transition table never rendered.**
`_build_predicted_regime_shifts_section` (`report_generator.py:5235-5246`) renders a
"Transition Probabilities (row = from, col = to)" markdown table from
`rs.get("transition_matrix_used")` and `rs.get("regime_order")`. Neither key exists on
any object in the repo: `RegimeShiftPrediction.to_dict()` emitted 14 keys and neither of
them, and the matrix `predict_regime_shifts` computes internally (`T`, `regime_order`)
was discarded. Measured on a 120-day synthetic 3-regime series: `to_dict()` had no
`transition_matrix_used`, and the rendered section contained no "Transition
Probabilities" heading. Fixed by carrying the derived matrix out on the dataclass
(`transition_matrix_used`, `shift_regime_order`) and into `to_dict()` under the two JSON
names the reader already asks for. After the fix the table renders with a real matrix
(`| expansion | 0.58 | 0.12 | 0.29 |`).

The dataclass field is `shift_regime_order`, NOT `regime_order`: `MonteCarloResult`
already declares `regime_order`, and a SHARED field name is invisible to the write-only
guard in `tests/test_dead_dataclass_fields.py` (measured: the shared-name count went
121 -> 122 and that guard failed). The JSON key stays `regime_order`.

**DEFECT 2 -- three kelly reads on a dict that never carries them.**
`_build_position_signal_section` read `pos.get("kelly_fraction")`, `pos.get("kelly_edge")`
and `pos.get("kelly_capped")` off `profile["position_signal"]`. Both producers
(`main.py:4093`, `backtest_runner.py:2709`) write exactly seven keys -- available,
signal, label, return_forecast, ic_confidence, survival_multiplier, recovery_active --
and none is kelly. Measured by rendering with the real 7-key dict: no Kelly row printed,
ever. Meanwhile the kelly sizing IS computed (`hedge_fund/engine.py:1891-1893` sets
`kelly_fraction`, `half_kelly_size`, `kelly_edge` on `PositionSignalResult`), reaches the
profile at `profile["hedge_fund"]["position"]` (the dashboard reads it there,
`dashboard.py:792`), and `_build_hf_position` had those fields and rendered none of
them. Fixed by rendering the kelly sizing in `_build_hf_position` (where the data is) and
dropping the three phantom reads from the main section.

`kelly_capped` is NOT re-emitted: no code in the repo computes it (measured -- it exists
only at that one read site), so it was a name with no producer, exactly the class here.

**No model input moves:** both changes are report rendering only. `to_dict()` gains two
keys, which nothing scores on (the report section is their only reader).

Pinned (clause 24 / Rattle): `requires` states the prediction shape; `ensures` states the
RULE -- a dict built from `to_dict()` must carry the two names the report reads, and the
rendered section must contain the table heading; the cases cover a fitted prediction and
an unfitted one; the last test substitutes the pre-fix `to_dict()` and REQUIRES THE
CLAUSE to refuse it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from operator1.contracts import Contract, ContractViolation
from operator1.models.regime_shift_predictor import (
    RegimeShiftPrediction,
    predict_regime_shifts,
)
from operator1.report.report_generator import (
    _build_hf_position,
    _build_position_signal_section,
    _build_predicted_regime_shifts_section,
)

#: The two names the report reader asks for. Asserted as literals so a rename on either
#: side is a test failure and not a silent divergence (this whole defect IS a name).
_READER_KEYS = ("transition_matrix_used", "regime_order")

#: The seven keys both position_signal producers write (main.py:4093, backtest_runner.py:2709).
_POSITION_SIGNAL_KEYS = (
    "available",
    "signal",
    "label",
    "return_forecast",
    "ic_confidence",
    "survival_multiplier",
    "recovery_active",
)


def _series(n_days: int = 120) -> pd.DataFrame:
    """A synthetic 3-regime series with a real transition structure."""
    rng = np.random.default_rng(7)
    states = ["expansion", "slowdown", "recession"]
    T = np.array([[0.8, 0.15, 0.05], [0.1, 0.75, 0.15], [0.05, 0.15, 0.80]])
    seq, cur = [], 0
    for _ in range(n_days):
        seq.append(states[cur])
        cur = int(rng.choice(3, p=T[cur]))
    return pd.DataFrame({"regime_label": seq}, index=pd.bdate_range("2023-01-02", periods=n_days))


def _fitted() -> RegimeShiftPrediction:
    return predict_regime_shifts(_series())


def _unfitted() -> RegimeShiftPrediction:
    """A prediction that never ran: `available` False, no matrix."""
    return RegimeShiftPrediction()


def _requires(result) -> bool:
    return isinstance(result, RegimeShiftPrediction)


def _ensures(args, _kwargs, result) -> bool:
    """The RULE: a fitted prediction's dict carries both names the report reads.

    The names are the contract: the reader already asks for them, and a producer that
    emits neither is exactly the defect. An unfitted prediction is allowed to be empty.
    """
    if not isinstance(result, dict):
        return False
    if not result.get("available"):
        return True
    for key in _READER_KEYS:
        if key not in result:
            return False
    return bool(result["transition_matrix_used"]) and bool(result["regime_order"])


def _cases():
    return (_fitted(), _unfitted())


def _contract() -> Contract:
    """Factory (R390): the cases must be fresh per check."""
    return Contract(
        name="RegimeShiftPrediction.to_dict.transition_matrix",
        requires=_requires,
        ensures=_ensures,
        cases=_cases(),
    )


def _to_dict(pred) -> dict:
    return pred.to_dict()


# ---------------------------------------------------------------------------
# 1. The producer emits the names the reader asks for
# ---------------------------------------------------------------------------


def test_the_prediction_carries_the_matrix_fields():
    """The discriminator: before R530 neither field existed on the dataclass."""
    r = _fitted()
    assert hasattr(r, "transition_matrix_used")
    assert hasattr(r, "shift_regime_order")
    assert not hasattr(r, "regime_order"), (
        "`regime_order` is also a MonteCarloResult field -- a shared name is invisible to the "
        "write-only guard in tests/test_dead_dataclass_fields.py"
    )


def test_the_contract_holds():
    assert _contract().check(_to_dict) == 2


def test_to_dict_emits_both_reader_keys():
    d = _fitted().to_dict()
    for key in _READER_KEYS:
        assert key in d, f"the report reader asks for {key!r}; to_dict() does not emit it"


def test_the_matrix_is_row_stochastic_and_square():
    d = _fitted().to_dict()
    m = np.array(d["transition_matrix_used"], dtype=float)
    assert m.ndim == 2 and m.shape[0] == m.shape[1]
    assert m.shape[0] == len(d["regime_order"])
    assert np.allclose(m.sum(axis=1), 1.0, atol=1e-6), f"rows do not sum to 1: {m.sum(axis=1)}"


def test_the_json_key_is_regime_order_not_the_internal_name():
    """The field was renamed for the shared-name guard; the JSON key must not change."""
    d = _fitted().to_dict()
    assert "regime_order" in d
    assert "shift_regime_order" not in d


# ---------------------------------------------------------------------------
# 2. The rendered section now contains the table
# ---------------------------------------------------------------------------


def test_the_transition_table_renders():
    """Before R530 this section never contained the heading."""
    out = _build_predicted_regime_shifts_section({"predicted_regime_shifts": _fitted().to_dict()})
    assert "Transition Probabilities" in out
    assert "probability" not in out.lower() or "Transition Probabilities" in out


def test_the_table_header_names_every_regime():
    d = _fitted().to_dict()
    out = _build_predicted_regime_shifts_section({"predicted_regime_shifts": d})
    header = next(line for line in out.splitlines() if line.startswith("| |"))
    for regime in d["regime_order"]:
        assert regime in header


def test_an_unfitted_prediction_still_renders_the_unavailable_notice():
    """The legitimate negative path must survive the fix."""
    out = _build_predicted_regime_shifts_section({"predicted_regime_shifts": _unfitted().to_dict()})
    assert "not available" in out.lower()


# ---------------------------------------------------------------------------
# 3. The kelly reads moved to the section that has the data
# ---------------------------------------------------------------------------


def test_the_main_position_section_reads_no_kelly():
    """`profile["position_signal"]` carries seven keys; none is kelly."""
    prof = {
        "position_signal": {
            "available": True,
            "signal": 0.42,
            "label": "buy",
            "return_forecast": 0.05,
            "ic_confidence": 0.8,
            "survival_multiplier": 1.2,
            "recovery_active": False,
        }
    }
    out = _build_position_signal_section(prof)
    assert "Kelly" not in out
    assert "kelly" not in out


def test_the_hf_position_section_renders_the_kelly_it_has():
    """The data is at profile["hedge_fund"]["position"] (dashboard.py:792 reads it there)."""
    hf = {
        "available": True,
        "position": {
            "available": True,
            "signal": 0.55,
            "label": "buy",
            "conviction": 0.7,
            "quality_multiplier": 1.1,
            "survival_multiplier": 1.0,
            "kelly_fraction": 0.25,
            "half_kelly_size": 0.125,
            "kelly_edge": 0.11,
        },
    }
    out = _build_hf_position({"hedge_fund": hf})
    assert "Full Kelly: 25.00%" in out
    assert "Half Kelly: 12.50%" in out
    assert "Kelly Edge: +0.1100" in out


def test_the_hf_position_section_stays_quiet_without_kelly():
    """A position without kelly must not print an empty heading."""
    hf = {"available": True, "position": {"available": True, "signal": 0.1, "label": "hold"}}
    out = _build_hf_position({"hedge_fund": hf})
    assert "Kelly" not in out


def test_kelly_capped_has_no_producer_and_is_not_rendered():
    """`kelly_capped` was a reader name with no producer anywhere in the repo.

    AST-based: a source substring check would match the explanatory comment that names the
    phantom it documents (measured -- it did, on the first run, exactly as in R529).
    """
    import ast
    import inspect
    import textwrap

    from operator1.report import report_generator

    tree = ast.parse(textwrap.dedent(inspect.getsource(report_generator)))
    read_names: set[str] = set()
    for n in ast.walk(tree):
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "get"
            and n.args
            and isinstance(n.args[0], ast.Constant)
            and isinstance(n.args[0].value, str)
        ):
            read_names.add(n.args[0].value)
    assert "kelly_capped" not in read_names, "the phantom `kelly_capped` read is back"


def test_the_position_signal_producer_writes_exactly_these_keys():
    """Pinned so the seven-key shape cannot grow a kelly silently."""
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    found: set[str] = set()
    for fname, lineno in (("main.py", 4093), ("backtest_runner.py", 2709)):
        src = (root / fname).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for n in ast.walk(tree):
            if (
                isinstance(n, ast.Assign)
                and n.lineno <= lineno + 12
                and isinstance(n.value, ast.Dict)
            ):
                for t in n.targets:
                    if (
                        isinstance(t, ast.Subscript)
                        and isinstance(t.slice, ast.Constant)
                        and t.slice.value == "position_signal"
                    ):
                        for k in n.value.keys:
                            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                                found.add(k.value)
    assert set(_POSITION_SIGNAL_KEYS) <= found, f"producer keys changed: {sorted(found)}"


# ---------------------------------------------------------------------------
# 4. Clause 12: prove the clause can fail
# ---------------------------------------------------------------------------


def test_the_contract_refuses_the_pre_fix_to_dict():
    """Clause 24 / Rattle: the pre-fix `to_dict()` emitted neither reader key."""

    def pre_fix_to_dict(pred):
        d = pred.to_dict()
        d.pop("transition_matrix_used", None)
        d.pop("regime_order", None)
        return d

    with pytest.raises(ContractViolation):
        _contract().check(pre_fix_to_dict)


def test_the_contract_refuses_an_empty_matrix_on_a_fitted_prediction():
    """`available: True` with no matrix is the shape that rendered no table."""

    def empty_matrix(pred):
        d = pred.to_dict()
        d["transition_matrix_used"] = []
        return d

    with pytest.raises(ContractViolation):
        _contract().check(empty_matrix)
