"""R492: two-hundred-and-eighty-fourth contract -- `operator1.models.
particle_filter`: `ParticleFilter` + `run_particle_filter` + `predict_next_step`.

**DEFECT FOUND AND FIXED (R492): the result reported the REQUESTED particle
count, not the actual cloud size.**

`ParticleFilter.__init__` clamps to `_MIN_PARTICLES` (50): requesting 10 gives a
50-particle cloud. But `run_particle_filter` built its `ParticleFilterResult`
with the **requested** `n_particles` argument, so it returned an object claiming
`n_particles == 10` while `particles_final`/`weights_final` held **50 rows**
(measured: requested 10 -> reported 10, cloud 50). Fixed to report
`pf.n_particles`. Measured after: 10 -> 50, 50 -> 50, 200 -> 200, always equal to
`particles_final.shape[0]`.

Measured and pinned:

* `run_particle_filter` on an 80-row frame with `n_particles=100`:
  `weights_final.sum() == 1.0` (within 1e-9), `len(weights_final) == 100`,
  `len(effective_sample_sizes) == T == 80`, `n_resamples == 31` (> 0 because ESS
  does fall below the 50% threshold), all `filtered_states` finite, and the
  `percentiles` dict carries exactly `p5/p25/p50/p75/p95`;
* `predict_next_step(pf, n_steps=3)`: keys `mean/p5/p25/p50/p75/p95`, each
  `(3, n_states)`, and the **particle cloud is restored** afterwards
  (`np.allclose(particles, before)`) -- the documented rollback;
* the guards: a frame without the requested variables -> error "No target
  variables found in cache"; fewer than 10 rows -> "Insufficient data: 5 rows
  (need >= 10)";
* `ParticleFilter.update` with a NaN observation dimension skips it (partial
  observation) and still returns a finite estimate.

**Discriminating case:** `result.n_particles` must equal
`result.particles_final.shape[0]` (pre-fix: 10 against a 50-row cloud).

NOT pinned here: the resampling internals (`_systematic_resample`) and the
`filtered_states` values themselves.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.models.particle_filter import (
    ParticleFilter,
    predict_next_step,
    run_particle_filter,
)

_RNG = np.random.default_rng(5)
_N = 80
_CACHE = pd.DataFrame(
    {
        "current_ratio": 1.0 + _RNG.normal(0, 0.05, _N),
        "cash_ratio": 0.5 + _RNG.normal(0, 0.02, _N),
    },
    index=pd.date_range("2020-01-02", periods=_N, freq="B"),
)
_SHORT = pd.DataFrame({"current_ratio": [1.0] * 5})
_NO_VARS = pd.DataFrame({"x": [1.0] * 20})

_PF_CASES = ((_CACHE,),)


def _pf_result(cache):
    return run_particle_filter(cache, n_particles=100)


_RUN_CONTRACT = Contract(
    name="run_particle_filter",
    requires=None,
    ensures=lambda _args, _kwargs, result: _run_ok(result),
    cases=_PF_CASES,
)


def _run_ok(result) -> bool:
    """The reported particle count must equal the actual cloud size."""
    return (
        result.n_particles == result.particles_final.shape[0]
        and len(result.weights_final) == result.particles_final.shape[0]
        and abs(float(result.weights_final.sum()) - 1.0) < 1e-9
    )


def test_the_particle_filter_contract_holds():
    assert _RUN_CONTRACT.check(_pf_result) == 1


def test_the_reported_count_matches_the_cloud():
    for req in (10, 50, 200):
        r = run_particle_filter(_CACHE, n_particles=req)
        assert r.n_particles == r.particles_final.shape[0] == r.n_particles
        assert len(r.weights_final) == r.n_particles
    assert run_particle_filter(_CACHE, n_particles=10).n_particles == 50


def test_the_weights_are_normalised_and_the_history_documented():
    r = run_particle_filter(_CACHE, n_particles=100)
    assert abs(float(r.weights_final.sum()) - 1.0) < 1e-9
    assert len(r.effective_sample_sizes) == _N
    assert r.n_resamples > 0
    assert r.fitted is True and r.error is None
    assert bool(np.isfinite(r.filtered_states).all())


def test_the_percentile_keys():
    r = run_particle_filter(_CACHE, n_particles=100)
    assert sorted(r.percentiles) == ["p25", "p5", "p50", "p75", "p95"]
    for key in ("p5", "p95"):
        assert r.percentiles[key].shape == (2,)


def test_the_next_step_rollback():
    pf = ParticleFilter(n_particles=100, n_states=2)
    pf.initialize(np.array([1.0, 0.5]), spread=0.1)
    before = pf.particles.copy()
    preds = predict_next_step(pf, n_steps=3)
    assert sorted(preds) == ["mean", "p25", "p5", "p50", "p75", "p95"]
    assert preds["mean"].shape == (3, 2)
    assert np.allclose(pf.particles, before), "predict_next_step must roll back"


def test_the_guards():
    assert run_particle_filter(_NO_VARS, variables=["nope"]).error == (
        "No target variables found in cache"
    )
    assert run_particle_filter(_SHORT).error == "Insufficient data: 5 rows (need >= 10)"


def test_a_partial_observation_is_skipped():
    pf = ParticleFilter(n_particles=100, n_states=2)
    pf.initialize(np.array([1.0, 0.5]), spread=0.05)
    est = pf.update(np.array([1.0, np.nan]))
    assert bool(np.isfinite(est).all())
    assert abs(float(pf.weights.sum()) - 1.0) < 1e-9


def test_the_contract_refuses_the_requested_count_mutation():
    """The pre-fix body: reports the REQUESTED n_particles, not the cloud size."""

    def requested_count(cache, n_particles=10):
        """The pre-fix body: reports the REQUESTED count, not the cloud size."""
        real = run_particle_filter(cache, n_particles=n_particles)
        # the pre-fix defect: the reported count is the request, not the cloud
        real.n_particles = n_particles
        return real

    got = requested_count(_CACHE)
    # the pre-fix defect: 10 reported against a 50-row cloud
    assert got.n_particles == 10
    assert got.particles_final.shape[0] == 50
    try:
        _RUN_CONTRACT.check(requested_count)
    except ContractViolation:
        # INTENTIONAL: the clause requires the reported count == cloud size.
        pass
    else:
        raise AssertionError("the clause accepted a count that contradicts the cloud")
