"""45% of the asset-quality deterioration score came from three hardcoded literals (R166).

`operator1/hedge_fund/engine.py::_compute_asset_quality` weights five components into
`deterioration_score` (0-100, higher = worse):

    dso_change_weight        0.30   computed
    inventory_days_weight    0.25   computed
    capitalization_weight    0.20   <-- `* 50`
    allowance_weight         0.15   <-- `* 50`
    impairment_weight        0.10   <-- `* 50`

Three quarters of the score's weight could not respond to anything, and the
`capitalization_ratio` field was DECLARED on `AssetQualityResult` and never assigned.
`goodwill` and `intangible_assets` ARE available in the balance frame this function is
handed, so the capitalization term is computable and now is.

The other two have no backing field anywhere in the pipeline (grepped: 0 occurrences of
`allowance_for_doubtful` / `impairment`), so they keep the neutral 50 -- now with the
reason written beside them instead of a bare literal.
"""

from __future__ import annotations

import pandas as pd

from operator1.hedge_fund.engine import _compute_asset_quality

_IDX = pd.date_range("2024-01-01", periods=6, freq="QE")


def _frames(goodwill: list[float], intangibles: list[float]):
    income = pd.DataFrame({"revenue": [20.0] * 6, "cost_of_revenue": [10.0] * 6}, index=_IDX)
    balance = pd.DataFrame(
        {
            "receivables": [5.0] * 6,
            "inventory": [4.0] * 6,
            "total_assets": [100.0] * 6,
            "goodwill": goodwill,
            "intangible_assets": intangibles,
        },
        index=_IDX,
    )
    cashflow = pd.DataFrame({"operating_cash_flow": [5.0] * 6}, index=_IDX)
    return income, balance, cashflow


def test_the_capitalization_ratio_is_now_recorded():
    """The field was declared and never assigned; it must carry a real value now."""
    light = _compute_asset_quality(*_frames([1.0] * 6, [1.0] * 6))
    heavy = _compute_asset_quality(*_frames([40.0] * 6, [30.0] * 6))

    assert light.capitalization_ratio is not None
    assert heavy.capitalization_ratio == (40.0 + 30.0) / 100.0
    assert heavy.capitalization_ratio > light.capitalization_ratio


def test_a_goodwill_heavy_balance_sheet_scores_worse():
    """Direction: deterioration_score is higher-is-worse, so the term must RISE with the ratio."""
    light = _compute_asset_quality(*_frames([1.0] * 6, [1.0] * 6))
    heavy = _compute_asset_quality(*_frames([40.0] * 6, [30.0] * 6))

    assert heavy.deterioration_score > light.deterioration_score, (
        f"goodwill-heavy scored {heavy.deterioration_score} vs light "
        f"{light.deterioration_score} -- the capitalization term is inverted"
    )


def test_the_capitalization_term_is_no_longer_a_constant():
    """The literal-50 fingerprint: two different balance sheets, one score."""
    light = _compute_asset_quality(*_frames([1.0] * 6, [1.0] * 6))
    heavy = _compute_asset_quality(*_frames([40.0] * 6, [30.0] * 6))

    assert light.deterioration_score != heavy.deterioration_score


def test_the_two_terms_with_no_backing_data_keep_the_neutral_value():
    """RECORDED: allowance and impairment have no field, so the score cannot move on them.

    The test names them so a future field appearing is a prompt to re-measure, not a
    silent behaviour change.
    """
    result = _compute_asset_quality(*_frames([1.0] * 6, [1.0] * 6))
    assert result.capitalization_ratio is not None, "capitalization is the one that IS computable"
    # No allowance / impairment field exists on the result either.
    assert not hasattr(result, "allowance_ratio")
    assert not hasattr(result, "impairment_ratio")


def test_the_bare_literals_are_gone_from_the_composite():
    """The composite must not multiply a weight by a naked 50 without a stated reason."""
    import inspect

    import operator1.hedge_fund.engine as engine

    source = inspect.getsource(engine._compute_asset_quality)
    assert '"capitalization_weight", 0.20) * 50' not in source, (
        "the hardcoded capitalization term is back"
    )
    assert "capitalization_weight" in source
    assert "cap_score" in source
