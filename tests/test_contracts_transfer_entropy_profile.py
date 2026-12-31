"""R525: three-hundred-and-eighteenth contract -- the transfer-entropy MATRIX must become
facts, not an empty list and not a pandas internal dump.

**CONFIRMED AND FIXED (R525), three coupled defects around one producer/consumer type
mismatch.**

`compute_transfer_entropy` (`models/causality.py:138`) returns a **pandas DataFrame**
whose entry ``(y, x)`` is the information flow from ``x`` into ``y``. Three consumers
assumed something else:

1. **The report opened a claim section with zero pairs.**
   `model_synergies.build_unified_causal_network` read
   `getattr(transfer_entropy_result, "top_pairs", [])` then
   `getattr(..., "significant_pairs", [])` -- neither attribute exists on a DataFrame, so
   the transfer-entropy half of the unified causal network was always empty. Measured on
   a real 2x2 TE matrix (0.42 and 0.07): **n_te_pairs = 0, all_pairs = []**.
   `report_generator.py:2639-2657` renders `te["top_pairs"]`, gated on
   `te["available"]` -- and `_available_dict` set `available=True` on the DataFrame's
   `__dict__`, so the report printed the "Information Flow Analysis (Transfer Entropy)"
   heading, its methodology paragraph, and **no relationships** (measured on the shipped
   `cache/company_profile.json`).
2. **The shipped profile leaked pandas internals.** `_available_dict(DataFrame)` fell
   through `_to_dict` to the `__dict__` fallback, so the profile carried `_is_copy`,
   `_mgr`, `_item_cache`, `_attrs`, `_flags` and no fact data. Measured: `transfer_entropy`
   was the ONLY `extended_models` entry with leading-underscore keys (17 entries checked).
3. **A dead parameter duplicated a rule owned upstream.** `build_unified_causal_network`
   took `significance_threshold: float = 0.05`, never read it and was never passed it
   (vulture 100%). It could not be applied here: Granger pairs arrive pre-filtered by
   `compute_granger_causality(significance_level=...)` (`granger_causality.py:140`) and a
   TE pair carries no p-value at all. Removed (clause 14: no second copy of an upstream
   rule).

**The fix is one canonical converter** -- `format_transfer_entropy_for_profile` in
`models/causality.py`, following the `format_analogs_for_profile` /
`format_shap_for_profile` house pattern -- used by the report path (both `main.py` and
`backtest_runner.py`) and by `build_unified_causal_network`. Measured after: the 2x2
matrix yields `n_pairs=2`, `top_pairs=[{source: vol, target: ret, te_value: 0.42},
{source: ret, target: vol, te_value: 0.07}]`, `mean_te=0.1225`, no leading-underscore
keys, JSON-serialisable; `build_unified_causal_network` now reports `n_te_pairs=2` with
`method="transfer_entropy"`.

The ZERO matrix (`compute_transfer_entropy` returns one for insufficient data,
`causality.py:181`) must read `available=False` -- not sixteen zero-strength pairs, which
would be a claim where there is no information.

Pinned (clause 24 / Rattle): `requires` needs a DataFrame; `ensures` states the RULE --
every reported pair is a strictly positive, non-diagonal entry of the input matrix with
the input's own row/column as target/source, sorted by flow, and every such entry is
present; a matrix with no positive off-diagonal entry must report `available=False`. The
last test breaks the body (returns the pre-fix empty pair list) and REQUIRES the clause
to refuse it.
"""

from __future__ import annotations

import json

import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models.causality import format_transfer_entropy_for_profile
from operator1.models.model_synergies import build_unified_causal_network

_VARS = ["ret", "vol", "cash"]


def _matrix() -> pd.DataFrame:
    """A 3x3 TE matrix: entry (y, x) = flow from x into y."""
    m = pd.DataFrame(
        [[0.0, 0.42, 0.11], [0.07, 0.0, 0.30], [0.0, 0.0, 0.0]],
        index=_VARS,
        columns=_VARS,
    )
    return m


def _zero_matrix() -> pd.DataFrame:
    return pd.DataFrame(0.0, index=_VARS, columns=_VARS)


def _requires(matrix) -> bool:
    return isinstance(matrix, pd.DataFrame)


def _ties_out(matrix: pd.DataFrame) -> dict[tuple[str, str], float]:
    """The (source, target) -> value map the matrix itself claims, positive and off-diagonal."""
    out: dict[tuple[str, str], float] = {}
    for target in matrix.columns:
        for source in matrix.columns:
            if source == target:
                continue
            v = float(matrix.loc[target, source])
            if v > 0:
                out[(str(source), str(target))] = v
    return out


def _ensures(args, _kwargs, result) -> bool:
    """The RULE: the reported pairs ARE the matrix's positive off-diagonal entries.

    * `available` is True exactly when the matrix has at least one positive flow;
    * every reported pair is an entry of the input with its own source/target/value;
    * every positive off-diagonal entry is reported (no silent loss);
    * the list is sorted by descending flow;
    * no pair is a self-loop and no key leaks a leading underscore (the pandas internals).
    """
    matrix = args[0]
    expected = _ties_out(matrix)

    if not isinstance(result, dict):
        return False
    if any(str(k).startswith("_") for k in result):
        return False
    if not expected:
        return result.get("available") is False and not result.get("top_pairs")

    if result.get("available") is not True:
        return False
    pairs = result.get("top_pairs") or []
    reported = {(p["source"], p["target"]): p["te_value"] for p in pairs}
    if len(reported) != len(pairs):
        return False
    for key, value in reported.items():
        if key not in expected:
            return False
        if abs(value - expected[key]) > 1e-6:
            return False
    if reported.keys() != expected.keys():
        return False
    flows = [p["te_value"] for p in pairs]
    return flows == sorted(flows, reverse=True)


def _cases():
    """Real argument tuples of the formatter (the Contract unpacks a case as args)."""
    return (_matrix(), _zero_matrix())


def _contract() -> Contract:
    """A factory: fresh case objects per check (the R390 shape)."""
    return Contract(
        name="format_transfer_entropy_for_profile",
        requires=_requires,
        ensures=_ensures,
        cases=_cases(),
    )


def test_the_contract_holds():
    assert _contract().check(format_transfer_entropy_for_profile) == 2


def test_a_real_matrix_yields_its_direction_and_strength():
    """The discriminator: pre-fix the pair list was empty."""
    out = format_transfer_entropy_for_profile(_matrix())
    assert out["available"] is True
    assert out["n_pairs"] == 4
    first = out["top_pairs"][0]
    assert (first["source"], first["target"]) == ("vol", "ret")
    assert first["te_value"] == 0.42


def test_the_profile_payload_is_json_safe_and_leaks_no_pandas_internals():
    """defect 2: `_available_dict(DataFrame)` shipped `_mgr`, `_item_cache`, `_flags`."""
    out = format_transfer_entropy_for_profile(_matrix())
    assert isinstance(json.dumps(out), str)
    assert not [k for k in out if str(k).startswith("_")]


def test_an_insufficient_data_zero_matrix_makes_no_claim():
    """`compute_transfer_entropy` returns a zero matrix for <30 rows."""
    out = format_transfer_entropy_for_profile(_zero_matrix())
    assert out["available"] is False
    assert out.get("top_pairs", []) == []


def test_the_unified_network_now_sees_the_transfer_entropy_half():
    """defect 1: the TE half read `top_pairs` off a DataFrame -> always empty."""
    unified = build_unified_causal_network(None, _matrix())
    assert unified["n_te_pairs"] == 4
    assert all(p["method"] == "transfer_entropy" for p in unified["all_pairs"])
    assert unified["all_pairs"][0]["strength"] == 0.42


def test_the_contract_refuses_the_pre_fix_empty_body():
    """Clause 24 / Rattle: the pre-fix body read a missing attribute and returned []."""

    def broken_body(matrix):
        return {"available": True, "top_pairs": []}

    try:
        _contract().check(broken_body)
    except ContractViolation as exc:
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted an empty pair list for a matrix with flow")
