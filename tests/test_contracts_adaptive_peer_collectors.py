"""R448: two-hundred-and-fortieth contract -- `analysis.adaptive_thresholds.
_collect_peer_latest` and `_collect_vanity_peer_metric`, the two peer-value
collectors the adaptive threshold calibration feeds on.

`_collect_peer_latest(metric, linked_caches) -> list[float]`: for each peer
cache, skip when the metric column is missing or all-NaN; take the **last
non-NaN** value; skip it when it is NaN or infinite; keep the rest in dict
order.

`_collect_vanity_peer_metric(metric_name, cache, linked_caches) -> list[float]`:
maps `rnd_intensity -> rd_expenses`, `sga_ratio -> sga_expenses`,
`exec_comp -> exec_compensation`, `marketing -> marketing_spend` (an unknown
name is used verbatim as the column); for each peer, skip when the column or
`revenue` is missing, when either series has no non-NaN values, or when
`|last revenue| < 1e-8`; otherwise append `abs(last metric / last revenue)`
unless NaN/inf. **The `cache` argument is accepted and never read.**

Measured and pinned:

* `_collect_peer_latest("current_ratio", ...)`: a peer with [1.0, 2.0] -> 2.0;
  [nan, 3.0] -> 3.0; a last-non-NaN-of-[4.5, nan] -> **4.5**; a missing column
  and an all-NaN column are skipped; an `inf` latest value is skipped -> the
  result is [2.0, 3.0, 4.5]; empty dict -> []; unknown metric -> [];
* `_collect_vanity_peer_metric("rnd_intensity", ...)`: peers (20/200=0.1,
  0/0 skip, no revenue skip, nan skip, |-8|/40=0.2) -> **[0.1, 0.2]**;
  `sga_ratio` on the same peers (no sga_expenses) -> [];
  an unknown name is used verbatim (`custom_col` 3/6 -> **0.5**); empty -> [].

**Discriminating cases:** the last-non-NaN selection, the inf/zero-revenue skips,
the abs() on a negative metric, the name->column mapping and the verbatim
fallback.

NOT pinned here: `_peer_percentile_threshold` and the rest of the module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.analysis.adaptive_thresholds import (
    _collect_peer_latest,
    _collect_vanity_peer_metric,
)
from operator1.contracts import Contract, ContractViolation

_PEERS = {
    "a": pd.DataFrame({"current_ratio": [1.0, 2.0]}),
    "b": pd.DataFrame({"current_ratio": [np.nan, 3.0]}),
    "c": pd.DataFrame({"other": [1.0]}),
    "d": pd.DataFrame({"current_ratio": [np.nan, np.nan]}),
    "e": pd.DataFrame({"current_ratio": [np.inf]}),
    "f": pd.DataFrame({"current_ratio": [4.5, np.nan]}),
}
_VPEERS = {
    "a": pd.DataFrame({"rd_expenses": [10.0, 20.0], "revenue": [100.0, 200.0]}),
    "b": pd.DataFrame({"rd_expenses": [5.0], "revenue": [0.0]}),
    "c": pd.DataFrame({"rd_expenses": [1.0]}),
    "d": pd.DataFrame({"rd_expenses": [np.nan], "revenue": [10.0]}),
    "e": pd.DataFrame({"rd_expenses": [-8.0], "revenue": [40.0]}),
}
_CUSTOM = {"a": pd.DataFrame({"custom_col": [3.0], "revenue": [6.0]})}


def _expected_latest(metric: str, linked_caches: dict) -> list[float]:
    import math

    values = []
    for peer_cache in linked_caches.values():
        if metric not in peer_cache.columns:
            continue
        series = peer_cache[metric].dropna()
        if series.empty:
            continue
        val = float(series.iloc[-1])
        if not math.isnan(val) and not math.isinf(val):
            values.append(val)
    return values


def _expected_vanity(metric_name: str, linked_caches: dict) -> list[float]:
    import math

    col_map = {
        "rnd_intensity": "rd_expenses",
        "sga_ratio": "sga_expenses",
        "exec_comp": "exec_compensation",
        "marketing": "marketing_spend",
    }
    col = col_map.get(metric_name, metric_name)
    values = []
    for peer_cache in linked_caches.values():
        if col not in peer_cache.columns or "revenue" not in peer_cache.columns:
            continue
        metric_series = peer_cache[col].dropna()
        revenue_series = peer_cache["revenue"].dropna()
        if metric_series.empty or revenue_series.empty:
            continue
        latest_metric = float(metric_series.iloc[-1])
        latest_revenue = float(revenue_series.iloc[-1])
        if abs(latest_revenue) < 1e-8:
            continue
        ratio = abs(latest_metric / latest_revenue)
        if not math.isnan(ratio) and not math.isinf(ratio):
            values.append(ratio)
    return values


_LATEST_CASES = (
    ("current_ratio", _PEERS),
    ("current_ratio", {}),
    ("nope", _PEERS),
)
_VANITY_CASES = (
    ("rnd_intensity", None, _VPEERS),
    ("sga_ratio", None, _VPEERS),
    ("custom_col", None, _CUSTOM),
    ("rnd_intensity", None, {}),
)

_LATEST_CONTRACT = Contract(
    name="_collect_peer_latest",
    requires=None,
    ensures=lambda args, _kwargs, result: _eq(result, _expected_latest(*args)),
    cases=_LATEST_CASES,
)
_VANITY_CONTRACT = Contract(
    name="_collect_vanity_peer_metric",
    requires=None,
    ensures=lambda args, _kwargs, result: _eq(result, _expected_vanity(args[0], args[2])),
    cases=_VANITY_CASES,
)


def _eq(a, b) -> bool:
    return len(a) == len(b) and all(abs(x - y) < 1e-12 for x, y in zip(a, b, strict=False))


def test_the_latest_contract_holds():
    assert _LATEST_CONTRACT.check(_collect_peer_latest) == len(_LATEST_CASES)


def test_the_latest_collector_values():
    assert _collect_peer_latest("current_ratio", _PEERS) == [2.0, 3.0, 4.5]
    assert _collect_peer_latest("current_ratio", {}) == []
    assert _collect_peer_latest("nope", _PEERS) == []


def test_the_vanity_contract_holds():
    assert _VANITY_CONTRACT.check(_collect_vanity_peer_metric) == len(_VANITY_CASES)


def test_the_vanity_collector_values():
    assert _collect_vanity_peer_metric("rnd_intensity", None, _VPEERS) == [0.1, 0.2]
    assert _collect_vanity_peer_metric("sga_ratio", None, _VPEERS) == []
    assert _collect_vanity_peer_metric("custom_col", None, _CUSTOM) == [0.5]
    assert _collect_vanity_peer_metric("rnd_intensity", None, {}) == []


def test_the_vanity_collector_ignores_the_cache_argument():
    # The second argument (the company's own cache) is accepted but never read.
    assert _collect_vanity_peer_metric(
        "rnd_intensity", pd.DataFrame({"unrelated": [1.0]}), _VPEERS
    ) == [0.1, 0.2]


def test_the_contract_refuses_the_first_value_mutation():
    def first_value(metric: str, linked_caches: dict):
        """Bad: takes the FIRST non-NaN value instead of the last."""
        import math

        values = []
        for peer_cache in linked_caches.values():
            if metric not in peer_cache.columns:
                continue
            series = peer_cache[metric].dropna()
            if series.empty:
                continue
            val = float(series.iloc[0])
            if not math.isnan(val) and not math.isinf(val):
                values.append(val)
        return values

    assert first_value("current_ratio", _PEERS) != _collect_peer_latest("current_ratio", _PEERS)
    try:
        _LATEST_CONTRACT.check(first_value)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse first-value selection.
        pass
    else:
        raise AssertionError("the clause accepted first-value selection")


def test_the_contract_refuses_the_no_abs_mutation():
    def no_abs(metric_name: str, cache, linked_caches: dict):
        """Bad: drops abs() so a negative metric yields a negative ratio."""
        col_map = {
            "rnd_intensity": "rd_expenses",
            "sga_ratio": "sga_expenses",
            "exec_comp": "exec_compensation",
            "marketing": "marketing_spend",
        }
        col = col_map.get(metric_name, metric_name)
        values = []
        for peer_cache in linked_caches.values():
            if col not in peer_cache.columns or "revenue" not in peer_cache.columns:
                continue
            ms = peer_cache[col].dropna()
            rs = peer_cache["revenue"].dropna()
            if ms.empty or rs.empty:
                continue
            lm, lr = float(ms.iloc[-1]), float(rs.iloc[-1])
            if abs(lr) < 1e-8:
                continue
            values.append(lm / lr)
        return values

    assert no_abs("rnd_intensity", None, _VPEERS) != _collect_vanity_peer_metric(
        "rnd_intensity", None, _VPEERS
    )
    try:
        _VANITY_CONTRACT.check(no_abs)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the missing abs().
        pass
    else:
        raise AssertionError("the clause accepted a body without abs()")
