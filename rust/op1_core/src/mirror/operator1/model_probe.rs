//! MIRROR of `operator1/model_probe.py`.
//! Probe individual models as calculators, standalone or in the pipeline.
//! 
//! Every model in ``operator1.models`` should be reusable in two ways:
//! 
//! 1. **Standalone ("calculator")** -- call it directly on an input you build, and
//!    read a result back. No pipeline state, no hidden globals.
//! 2. **In the pipeline** -- the stages call the same entry point on the enriched
//!    cache.
//! 
//! This module makes the first mode reliable. The problem it solves: a model that
//! is stochastic by construction (the particle filter draws noise) returns slightly
//! different values on every call, so a test cannot tell "the model changed" from
//! "the dice changed". ``probe()`` fixes that by seeding deterministically, and
//! ``is_seed_sensitive()`` tells you which models need that treatment.
//! 
//! Usage
//! -----
//!     from operator1.model_probe import probe, oracle, is_seed_sensitive
//! 
//!     # Same inputs -> same outputs, always. Safe to assert on.
//!     r1 = probe("fit_ets", close)
//!     r2 = probe("fit_ets", close)
//!     assert oracle(r1) == oracle(r2)
//! 
//!     # Sample different possibilities from a stochastic model.
//!     a = probe("fit_particle_filter", close, seed=1)
//!     b = probe("fit_particle_filter", close, seed=2)
//! 
//!     # Which models actually vary with the seed?
//!     is_seed_sensitive("fit_particle_filter")   # -> True
//!     is_seed_sensitive("fit_ets")               # -> False
//! 
//! ``SEED_SENSITIVE`` records what was measured on this codebase, not what was
//! assumed. It was established by running each model twice with an identical seed
//! (must match) and again with a different seed (may differ). A model listed as
//! sensitive may still be agreeably stable on easy inputs -- sensitivity is a
//! property of the estimator, not a guarantee of visible spread.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Seed NumPy and stdlib RNGs for the duration of the block.
/// python: def seeded(seed)
pub fn r_seeded() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::seeded") }

/// Whether ``name`` is known to draw random numbers.
/// python: def is_seed_sensitive(name)
pub fn r_is_seed_sensitive() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::is_seed_sensitive") }

/// A plain price series, suitable for any series-taking model.
/// python: def _series(n, seed)
pub fn r__series() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_series") }

/// A daily cache with the columns the cache-taking models expect.
/// python: def _cache(n, seed)
pub fn r__cache() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_cache") }

/// The standalone input this model expects, for probing one on its own.
/// python: def model_inputs(name)
pub fn r_model_inputs() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::model_inputs") }

/// The shared ``n_forecast`` default for series models.
/// python: def _series_kwargs(kwargs)
pub fn r__series_kwargs() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_series_kwargs") }

/// Import *attribute* from *module* lazily.
/// python: def _import(module, attribute)
pub fn r__import() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_import") }

/// The PID probe: a fresh controller bank per call (see ``stateful``).
/// python: def _pid_component()
pub fn r__pid_component() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_pid_component") }

/// The graph-risk probe: a fixed relationship fixture.
/// python: def _graph_risk_component()
pub fn r__graph_risk_component() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_graph_risk_component") }

/// Invoke the registered adapter for *name*.
/// python: def _dispatch(name, data, **kwargs)
pub fn r__dispatch() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_dispatch") }

/// Run one model standalone, reproducibly.
/// python: def probe(name, data, seed, **kwargs)
pub fn r_probe() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::probe") }

/// A stable, comparable fingerprint of any model result.
/// python: def oracle(result)
pub fn r_oracle() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::oracle") }

/// Did this result come from a fallback rather than the real model?
/// python: def used_fallback(result, expected_name)
pub fn r_used_fallback() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::used_fallback") }

/// Run every registered model and report a machine-readable verdict.
/// python: def _run_registry_cli(argv)
pub fn r__run_registry_cli() -> pyo3::PyResult<()> { todo!("port operator1/model_probe.py::_run_registry_cli") }

