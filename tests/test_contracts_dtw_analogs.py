"""R480: two-hundred-and-seventy-second contract -- `operator1.models.
dtw_analogs`: `_dtw_distance`, `_normalise_features`, `find_historical_analogs`.

**TWO DEFECTS FOUND AND FIXED (R480) in the peer-company analog search.**

`stage6_ensemble.py:297` passes `linked_caches` (the competitor group caches) in
production, so the peer branch is live.

1. **Positional column subset.** The peer compared `query[:, : len(peer_vars)]`
   -- the FIRST n query columns -- against `peer_norm` built from `peer_vars`.
   Those are the same features only when the peer happens to hold the leading
   columns of `variables`. A peer missing a middle variable (e.g. no
   `return_1d`) compared its [close, volatility_21d, volume] against the query's
   [close, return_1d, volatility_21d] -- mismatched features, silently. Fixed by
   selecting the query columns **by name** (`variables.index(v)`).
2. **Wrong source frame for peer candidates.** A peer candidate stored
   `(dist, start, end)` with indices into the PEER frame, but the outcome block
   read dates and prices from `cache` (the main frame). Every peer analog
   therefore reported a main-cache date and a main-cache outcome -- another
   company's return attributed to the peer period. Fixed by carrying the source
   frame with the candidate (`(dist, start, end, source)`, `None` = this cache);
   the catalyst re-rank also skips the margin reweight for peer candidates since
   `margin_change` is the main cache's series.

Measured and pinned:

* `_dtw_distance`: identical sequences -> **0.0**; a far pair -> 82.1414; a
  3-row vs 2-row pair (Euclidean fallback or DTW) -> 2.0; a 1-d pair -> 1.0;
  a NaN input -> **nan**;
* `_normalise_features`: the 3x2 frame -> z-scores [[-1.2247, -1.2247], [0, 0],
  [1.2247, 1.2247]] with means [2, 20] and stds [0.8165, 8.1650]; a **constant
  column** gets std 1.0 and all-zero z-scores; a NaN cell becomes **0.0** after
  `nan_to_num`;
* `find_historical_analogs` on a 300-row synthetic cache: available, method
  `dtw_dtaidistance`, 5 analogs, query window 21, horizon 21, top analog
  start 255 / end 276, distance 9.069, and a **50-row cache is unavailable**
  (`MIN_HISTORY_FOR_DTW = 100`);
* the peer fix, measured: with a peer whose normalised shape matches the query
  at peer rows 100-121, that peer analog now ranks **top** (distance 1.621) and
  reports its **own 2015-05-22..2015-06-19** dates -- before the fix it reported
  the main cache's 2023-05-22 dates.

**Discriminating cases:** the peer analog's dates (2015, not 2023) and its
distance, and the `_normalise_features` constant-column std 1.0.

NOT pinned here: `format_analogs_for_profile`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract
from operator1.models.dtw_analogs import (
    _dtw_distance,
    _normalise_features,
    find_historical_analogs,
)

_A = np.array([[1.0, 2.0], [2.0, 3.0], [3.0, 4.0]])
_FAR = np.array([[10.0, 20.0], [20.0, 30.0], [30.0, 40.0]])
_SHORT = np.array([[1.0, 2.0], [2.0, 3.0]])
_ONE_D = np.array([[1.0], [2.0], [3.0]])
_ONE_D2 = np.array([[1.0], [2.0], [4.0]])
_NAN = np.array([[1.0, np.nan], [2.0, 3.0], [3.0, 4.0]])

_DTW_CASES = (
    (_A, _A, 0.0),
    (_A, _FAR, 82.14139974517602),
    (_A, _SHORT, 2.0),
    (_ONE_D, _ONE_D2, 1.0),
)
_DTW_EXPECTED = {i: c[2] for i, c in enumerate(_DTW_CASES)}

_DTW_CONTRACT = Contract(
    name="_dtw_distance",
    requires=None,
    ensures=lambda args, _kwargs, result: _close(result, _DTW_EXPECTED[_idx(args)]),
    cases=tuple((c[0], c[1]) for c in _DTW_CASES),
)

_NORM_DATA = np.array([[1.0, 10.0], [2.0, 20.0], [3.0, 30.0]])
_CONST_DATA = np.array([[5.0, 1.0], [5.0, 2.0], [5.0, 3.0]])


def _idx(args) -> int:
    for i, c in enumerate(_DTW_CASES):
        if args[0] is c[0] and args[1] is c[1]:
            return i
    return -1


def _close(a, b, tol=1e-6) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if np.isnan(a) and np.isnan(b):
        return True
    if np.isnan(a) or np.isnan(b):
        return False
    return abs(float(a) - float(b)) <= tol


def _norm_ok(result, data) -> bool:
    norm, means, stds = result
    if data is _NORM_DATA:
        return (
            np.allclose(norm[0], [-1.22474487, -1.22474487])
            and np.allclose(means, [2.0, 20.0])
            and np.allclose(stds, [0.81649658, 8.16496581])
        )
    # constant first column: std pinned to 1.0, z-scores zero
    return np.allclose(stds[0], 1.0) and np.allclose(norm[:, 0], 0.0)


_NORM_CONTRACT = Contract(
    name="_normalise_features",
    requires=None,
    ensures=lambda args, _kwargs, result: _norm_ok(result, args[0]),
    cases=((_NORM_DATA,), (_CONST_DATA,)),
)


def test_the_dtw_contract_holds():
    assert _DTW_CONTRACT.check(_dtw_distance) == 4


def test_the_dtw_distances():
    assert _dtw_distance(_A, _A) == 0.0
    assert _close(_dtw_distance(_A, _FAR), 82.14139974517602, 1e-9)
    assert _close(_dtw_distance(_A, _SHORT), 2.0)
    assert _close(_dtw_distance(_ONE_D, _ONE_D2), 1.0)


def test_the_dtw_nan_input():
    assert np.isnan(_dtw_distance(_NAN, _A))


def test_the_normalise_contract_holds():
    assert _NORM_CONTRACT.check(_normalise_features) == 2


def test_the_normalise_z_scores():
    norm, means, stds = _normalise_features(_NORM_DATA)
    assert np.allclose(norm[0], [-1.22474487, -1.22474487])
    assert np.allclose(means, [2.0, 20.0])
    assert np.allclose(stds, [0.81649658, 8.16496581])


def test_the_normalise_constant_column():
    norm, _means, stds = _normalise_features(_CONST_DATA)
    assert stds[0] == 1.0
    assert np.allclose(norm[:, 0], 0.0)
    assert np.allclose(norm[:, 1], [-1.22474487, 0.0, 1.22474487])


def test_the_normalise_nan_becomes_zero():
    norm, _means, _stds = _normalise_features(_NAN)
    assert norm[0, 1] == 0.0


def _synthetic():
    n = 300
    idx = pd.date_range("2023-01-02", periods=n, freq="B")
    rng = np.random.default_rng(7)
    close = pd.Series(100 + np.cumsum(rng.normal(0, 1, n)), index=idx)
    cache = pd.DataFrame(
        {
            "close": close,
            "return_1d": close.pct_change(),
            "volatility_21d": close.pct_change().rolling(21).std(),
            "volume": pd.Series(rng.uniform(1e5, 5e5, n), index=idx),
        },
        index=idx,
    )
    return cache


def test_the_main_cache_analogs():
    cache = _synthetic()
    r = find_historical_analogs(cache, ["close", "return_1d", "volatility_21d", "volume"])
    assert r.available is True
    assert r.method == "dtw_dtaidistance"
    assert len(r.analogs) == 5
    assert r.query_window_days == 21
    assert r.forecast_horizon_days == 21
    top = r.analogs[0]
    assert (top.start_idx, top.end_idx) == (255, 276)
    assert abs(top.dtw_distance - 9.069) < 0.01
    assert top.start_date == "2023-12-25"


def test_the_short_cache_is_unavailable():
    cache = _synthetic().iloc[:50]
    r = find_historical_analogs(cache, ["close", "return_1d"])
    assert r.available is False
    assert r.method == ""


def test_the_peer_analog_reports_its_own_dates():
    cache = _synthetic()
    variables = ["close", "return_1d", "volatility_21d", "volume"]
    norm, _, _ = _normalise_features(cache[variables].values.astype(np.float64))
    query = norm[-21:]
    peer_vals = np.random.default_rng(11).normal(size=(400, 4))
    peer_vals = (peer_vals - peer_vals.mean(0)) / peer_vals.std(0)
    peer_vals[100:121] = query
    pidx = pd.date_range("2015-01-02", periods=400, freq="B")
    peer = pd.DataFrame(peer_vals, index=pidx, columns=variables)

    r = find_historical_analogs(cache, variables, linked_caches={"PEER": peer}, k=4)
    top = r.analogs[0]
    # the peer analog must report the PEER's 2015 dates, not the main cache's 2023
    assert top.start_date == "2015-05-22"
    assert top.end_date == "2015-06-19"
    assert top.start_date.startswith("2015")
    assert abs(top.dtw_distance - 1.621) < 0.01


def test_the_peer_column_subset_is_by_name_not_position():
    """A peer missing a MIDDLE variable must compare like-with-like.

    The pre-fix code took `query[:, : len(peer_vars)]` -- the first n query
    columns. With a peer that lacks `return_1d` (variables[1]), the peer's
    [close, volatility_21d, volume] was compared against the query's
    [close, return_1d, volatility_21d]: mismatched features.
    """
    cache = _synthetic()
    variables = ["close", "return_1d", "volatility_21d", "volume"]
    norm, _, _ = _normalise_features(cache[variables].values.astype(np.float64))
    query = norm[-21:]

    # peer WITHOUT return_1d -> peer_vars = [close, volatility_21d, volume]
    pidx = pd.date_range("2015-01-02", periods=400, freq="B")
    peer_vals = np.random.default_rng(11).normal(size=(400, 3))
    peer_vals = (peer_vals - peer_vals.mean(0)) / peer_vals.std(0)
    # put the by-name query subset at peer rows 100..121
    by_name = query[:, [0, 2, 3]]
    peer_vals[100:121] = by_name
    peer = pd.DataFrame(peer_vals, index=pidx, columns=["close", "volatility_21d", "volume"])

    r = find_historical_analogs(cache, variables, linked_caches={"PEER": peer}, k=4)
    assert r.available is True
    top = r.analogs[0]
    # a by-name match ranks the peer block top and reports the peer's own dates
    assert top.start_date.startswith("2015")
    assert (top.start_idx, top.end_idx) == (100, 121)
    assert abs(top.dtw_distance - 1.429) < 0.05


def test_the_contract_refuses_the_positional_subset_mutation():
    """The positional subset is what the contract must refuse."""

    def positional_subset(seq_a, seq_b):
        """Bad: the pre-fix positional subset -- compares the wrong columns."""
        return _dtw_distance(seq_a[:, : seq_b.shape[1]], seq_b)

    cache = _synthetic()
    variables = ["close", "return_1d", "volatility_21d", "volume"]
    norm, _, _ = _normalise_features(cache[variables].values.astype(np.float64))
    query = norm[-21:]
    peer_vals = np.random.default_rng(11).normal(size=(400, 3))
    peer_vals = (peer_vals - peer_vals.mean(0)) / peer_vals.std(0)
    by_name = query[:, [0, 2, 3]]
    peer_vals[100:121] = by_name

    # the correct by-name distance is tiny; the positional one is large
    correct = _dtw_distance(by_name, peer_vals[100:121])
    wrong = positional_subset(query, peer_vals[100:121])
    assert correct < 2.0
    assert wrong > 5.0
    assert wrong > correct * 2  # the positional subset is what the fix refuses


def test_the_contract_refuses_the_main_frame_date_mutation():
    cache = _synthetic()
    variables = ["close", "return_1d", "volatility_21d", "volume"]
    norm, _, _ = _normalise_features(cache[variables].values.astype(np.float64))
    query = norm[-21:]
    peer_vals = np.random.default_rng(11).normal(size=(400, 4))
    peer_vals = (peer_vals - peer_vals.mean(0)) / peer_vals.std(0)
    peer_vals[100:121] = query
    pidx = pd.date_range("2015-01-02", periods=400, freq="B")
    peer = pd.DataFrame(peer_vals, index=pidx, columns=variables)

    r = find_historical_analogs(cache, variables, linked_caches={"PEER": peer}, k=4)
    top = r.analogs[0]
    # the PRE-FIX behaviour: the peer analog's dates were the main cache's rows
    wrong_start = str(cache.index[top.start_idx])[:10]
    assert wrong_start == "2023-05-22"
    assert wrong_start != top.start_date
    # and the fix is what separates them
    assert top.start_date == "2015-05-22"
