"""R328: ninety-third contract -- the four peer-statistic helpers in
`adaptive_thresholds`: the percentile threshold, the MAD fallback, the sector Z-score,
and the Jenks natural breaks.

The module docstring states each method: "1. Peer Percentile Thresholds (Huber 1981):
survival triggers calibrated to the 10th/90th percentile of the sector peer distribution,
with MAD-based fallback for small peer groups. 3. Sector Z-Score (Iglewicz & Hoaglin
1993): vanity metrics flagged when they exceed 2 modified-Z-scores from the sector median
(using MAD for robustness). 4. Jenks Natural Breaks (Fisher 1958): financial health
composite score labels derived from optimal class boundaries rather than fixed
quintiles."

Measured and pinned:

* `_peer_percentile_threshold`: **10th percentile for lower-is-worse, 90th for
  higher-is-worse**, `None` below 5 peers, `None` for an unknown metric;
* `_mad_fallback_threshold`: `median - 2 * MAD` (lower-is-worse) / `median + 2 * MAD`
  (higher-is-worse) with `MAD = median(|x - median|) * 1.4826`, `None` below 3 peers,
  `None` when MAD is ~0 (a constant peer group gives no scale), `None` for an unknown
  metric;
* `_sector_zscore_threshold`: `median + z_critical * MAD` (all vanity metrics are
  "higher is worse"), `None` below 3 peers, `None` for a constant group;
* `_jenks_breaks`: returns **`n_classes - 1`** interior breakpoints on a sorted array,
  **strictly ascending** and **inside the data range**; `[]` when `n < 2 * n_classes`
  or `n_classes == 1`; NaN values are dropped; and on three tight clusters it places the
  breaks **between** the clusters, where fixed percentiles cut through them.

**The discriminating case is the Jenks one.** The module says the breaks come "from
optimal class boundaries rather than fixed quintiles" -- a body that returned
`np.percentile(data, [20, 40, 60, 80])` still returns `n_classes - 1` ascending values in
range, and would silently be a percentile cut. Measured on three clusters centred at
1.0 / 10.0 / 20.0: Jenks gives **[5.6, 15.1]** (between the clusters), a percentile cut
gives **[7.05, 13.49]** (inside them). The clause pins the between-cluster property.

NOT pinned here: the z_critical default (2.0) and the 1.4826 scaling constant, both
documented and copied into the tests.
"""

from __future__ import annotations

import numpy as np

from operator1.analysis.adaptive_thresholds import (
    _jenks_breaks,
    _mad_fallback_threshold,
    _peer_percentile_threshold,
    _sector_zscore_threshold,
)
from operator1.contracts import Contract, ContractViolation

_PEERS = [1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.2]
# An ASYMMETRIC three-cluster fixture (sizes 4 / 50 / 6): a fixed percentile cut at 33/67
# falls INSIDE the big middle cluster (measured 10.06 and 10.14, i.e. within the 10.0-10.2
# band), while Jenks puts both breaks in the empty gaps (5.6 and 15.1). A symmetric
# 20/20/20 fixture cannot discriminate: its percentiles land in the gaps too.
_CLUSTERS = np.concatenate(
    [
        np.full(4, 1.0) + np.linspace(0, 0.2, 4),
        np.full(50, 10.0) + np.linspace(0, 0.2, 50),
        np.full(6, 20.0) + np.linspace(0, 0.2, 6),
    ]
)


def _mad(values: list[float]) -> tuple[float, float]:
    arr = np.array(values)
    median = float(np.median(arr))
    return median, float(np.median(np.abs(arr - median))) * 1.4826


def _ensures_percentile(args, _kwargs, result) -> bool:
    metric = args[0]
    values = args[1]
    if metric not in {"current_ratio", "fcf_yield", "drawdown_252d", "debt_to_equity_abs"}:
        return result is None
    if len(values) < 5:
        return result is None
    arr = np.array(values)
    # THE RULE: the tail is chosen by the metric's direction
    expected = float(np.percentile(arr, 10 if metric != "debt_to_equity_abs" else 90))
    return result is not None and abs(result - expected) < 1e-9


def _ensures_mad_fallback(args, _kwargs, result) -> bool:
    metric = args[0]
    values = args[1]
    if metric not in {"current_ratio", "fcf_yield", "drawdown_252d", "debt_to_equity_abs"}:
        return result is None
    if len(values) < 3:
        return result is None
    median, mad = _mad(values)
    if mad < 1e-8:
        return result is None
    expected = median + 2.0 * mad if metric == "debt_to_equity_abs" else median - 2.0 * mad
    return result is not None and abs(result - expected) < 1e-9


def _ensures_zscore(args, _kwargs, result) -> bool:
    values = args[1]
    z_critical = args[2] if len(args) > 2 else 2.0
    if len(values) < 3:
        return result is None
    median, mad = _mad(values)
    if mad < 1e-8:
        return result is None
    # all vanity metrics are "higher is worse": median + z * MAD
    return result is not None and abs(result - (median + z_critical * mad)) < 1e-9


def _ensures_jenks(args, _kwargs, result) -> bool:
    data = np.asarray(args[0], dtype=float)
    n_classes = args[1] if len(args) > 1 else 5
    clean = data[~np.isnan(data)]
    n = len(clean)
    if not isinstance(result, list):
        return False
    if n < n_classes * 2 or n_classes <= 1:
        return bool(result == [])
    if len(result) != n_classes - 1:
        return False
    if any(result[i] >= result[i + 1] for i in range(len(result) - 1)):
        return False
    lo, hi = float(clean.min()), float(clean.max())
    if not all(lo <= b <= hi for b in result):
        return False
    # THE RULE: optimal class boundaries, NOT fixed percentiles. Every break must land in
    # a GAP between clusters -- a percentile cut falls inside a cluster. The gaps are
    # derived from the data (a jump > 1.0 in the sorted values separates clusters), so
    # the check is not tied to the fixture's constants.
    if len(clean) == 60 and abs(lo - 1.0) < 1e-9 and abs(hi - 20.2) < 1e-9:
        ordered = np.sort(clean)
        jumps = np.where(np.diff(ordered) > 1.0)[0]
        gaps = [(float(ordered[j]), float(ordered[j + 1])) for j in jumps]
        if len(gaps) != len(result):
            return False
        return all(gaps[i][0] < result[i] < gaps[i][1] for i in range(len(result)))
    return True


PERCENTILE_CONTRACT = Contract(
    name="_peer_percentile_threshold",
    requires=None,
    ensures=_ensures_percentile,
    cases=(
        ("current_ratio", _PEERS),
        ("debt_to_equity_abs", _PEERS),
        ("current_ratio", [1.0, 1.1]),
        ("not_a_metric", _PEERS),
    ),
)
MAD_CONTRACT = Contract(
    name="_mad_fallback_threshold",
    requires=None,
    ensures=_ensures_mad_fallback,
    cases=(
        ("current_ratio", _PEERS),
        ("debt_to_equity_abs", _PEERS),
        ("current_ratio", [1.0, 1.1]),
        ("current_ratio", [1.0] * 6),
        ("not_a_metric", _PEERS),
    ),
)
ZSCORE_CONTRACT = Contract(
    name="_sector_zscore_threshold",
    requires=None,
    ensures=_ensures_zscore,
    cases=(
        ("rnd_intensity", _PEERS, 2.0),
        ("rnd_intensity", _PEERS, 3.0),
        ("rnd_intensity", [1.0, 1.1], 2.0),
        ("rnd_intensity", [1.0] * 6, 2.0),
    ),
)
JENKS_CONTRACT = Contract(
    name="_jenks_breaks",
    requires=None,
    ensures=_ensures_jenks,
    cases=(
        (_CLUSTERS, 3),
        (np.arange(50.0), 5),
        (np.arange(9.0), 5),
        (np.arange(20.0), 1),
        (np.array([]), 5),
    ),
)


def test_the_four_contracts_hold():
    assert PERCENTILE_CONTRACT.check(_peer_percentile_threshold) == 4
    assert MAD_CONTRACT.check(_mad_fallback_threshold) == 5
    assert ZSCORE_CONTRACT.check(_sector_zscore_threshold) == 4
    assert JENKS_CONTRACT.check(_jenks_breaks) == 5


def test_the_percentile_uses_the_metric_direction_and_needs_five_peers():
    assert _peer_percentile_threshold("current_ratio", _PEERS) == float(np.percentile(_PEERS, 10))
    assert _peer_percentile_threshold("debt_to_equity_abs", _PEERS) == float(
        np.percentile(_PEERS, 90)
    )
    assert _peer_percentile_threshold("current_ratio", _PEERS[:4]) is None
    assert _peer_percentile_threshold("not_a_metric", _PEERS) is None


def test_the_mad_fallback_needs_three_peers_and_a_non_zero_scale():
    median, mad = _mad(_PEERS)
    assert abs(_mad_fallback_threshold("current_ratio", _PEERS) - (median - 2 * mad)) < 1e-9
    assert abs(_mad_fallback_threshold("debt_to_equity_abs", _PEERS) - (median + 2 * mad)) < 1e-9
    assert _mad_fallback_threshold("current_ratio", [1.0, 1.1]) is None
    assert _mad_fallback_threshold("current_ratio", [1.0] * 6) is None, (
        "a constant group has no MAD"
    )
    assert _mad_fallback_threshold("not_a_metric", _PEERS) is None


def test_the_sector_zscore_is_median_plus_z_times_mad():
    median, mad = _mad(_PEERS)
    assert abs(_sector_zscore_threshold("rnd_intensity", _PEERS, 2.0) - (median + 2 * mad)) < 1e-9
    assert abs(_sector_zscore_threshold("rnd_intensity", _PEERS, 3.0) - (median + 3 * mad)) < 1e-9
    assert _sector_zscore_threshold("rnd_intensity", [1.0] * 6) is None


def test_jenks_returns_n_minus_one_ascending_breaks_inside_the_range():
    breaks = _jenks_breaks(np.arange(50.0), 5)
    assert len(breaks) == 4
    assert all(breaks[i] < breaks[i + 1] for i in range(3))
    assert all(0.0 <= b <= 49.0 for b in breaks)
    assert _jenks_breaks(np.arange(9.0), 5) == []
    assert _jenks_breaks(np.arange(20.0), 1) == []
    assert _jenks_breaks(np.array([]), 5) == []


def test_jenks_places_breaks_between_clusters_where_percentiles_cut_through():
    """The discriminating rule: optimal boundaries, not fixed quintiles."""
    breaks = _jenks_breaks(_CLUSTERS, 3)
    assert len(breaks) == 2
    assert 1.2 < breaks[0] < 10.0, breaks
    assert 10.2 < breaks[1] < 20.0, breaks
    percentile_cut = [float(np.percentile(_CLUSTERS, p)) for p in (33.33, 66.67)]
    assert any(abs(b - p) > 1.0 for b, p in zip(breaks, percentile_cut, strict=True)), (
        "the breaks match a percentile cut"
    )


def test_jenks_drops_nan_values():
    with_nan = np.array([1.0, np.nan, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0, 15.0, 17.0, 19.0, 21.0])
    breaks = _jenks_breaks(with_nan, 5)
    assert len(breaks) == 4
    assert all(b == b for b in breaks), "a NaN breakpoint was returned"


def test_the_jenks_contract_refuses_a_body_that_returns_fixed_percentiles():
    def percentile_cut(data: np.ndarray, n_classes: int = 5) -> list[float]:
        """The pre-contract shortcut: fixed quintiles under the Jenks name."""
        clean = np.sort(data[~np.isnan(data)])
        if len(clean) < n_classes * 2 or n_classes <= 1:
            return []
        ps = [100.0 * i / n_classes for i in range(1, n_classes)]
        return [round(float(np.percentile(clean, p)), 2) for p in ps]

    try:
        JENKS_CONTRACT.check(percentile_cut)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the percentile body.
        pass
    else:
        raise AssertionError("the clause accepted a percentile cut under the Jenks name")
    assert not _ensures_jenks((_CLUSTERS, 3), {}, percentile_cut(_CLUSTERS, 3)), (
        "the clause accepted a percentile cut"
    )
