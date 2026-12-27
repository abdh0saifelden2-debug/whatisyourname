//! MIRROR of `operator1/features/steps.py`.
//! The declared list of feature-compute steps, with measured properties.
//! 
//! Rung 2 of ``plans/qlib-structure-round3-plan.md``. The value is not the list —
//! it is that the list is **checkable against reality**: a test asserts the
//! registry's names equal every ``compute_*`` defined in this package, so a new step
//! that nobody registers fails CI. That is the ``return_5d`` class of defect closed
//! structurally: a name that exists but is not wired.
//! 
//! ``readonly`` is **measured**, never declared. An earlier draft of the plan
//! assumed the frame-transformers were read-only. Measurement over a 300-row
//! fixture says otherwise: **7 of 14 mutate their input** and 7 do not. A wrong
//! ``True`` would make :class:`~operator1.features.processor.FnStep` pass a copy and
//! discard the mutations — silent data loss, the exact failure mode this codebase
//! keeps finding. So the flags below come from that measurement, and
//! ``tests/test_feature_steps.py`` re-runs it so a function that starts or stops
//! mutating cannot drift from its declaration.
//! 
//! Three steps need a second argument and are therefore registered with ``kwargs``
//! supplied by the caller (``options_signals`` needs a ticker, ``product_metrics``
//! a segment dict, ``six_proxies`` a profile). They are in the registry because they
//! **are** cache transformers; they are simply not runnable without that input.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// Import *name* from *module_path* lazily.
/// python: def _load(module_path, name)
pub fn r__load() -> pyo3::PyResult<()> { todo!("port operator1/features/steps.py::_load") }

/// Return ``{step_name: FnStep}`` for every cache-transforming step.
/// python: def build_steps(**overrides)
pub fn r_build_steps() -> pyo3::PyResult<()> { todo!("port operator1/features/steps.py::build_steps") }

/// Set form of :data:`STEP_NAMES`, for set comparison against reality.
/// python: def step_names()
pub fn r_step_names() -> pyo3::PyResult<()> { todo!("port operator1/features/steps.py::step_names") }

/// Return the steps in :data:`MAIN_PIPELINE_ORDER`, ready for ``run_steps``.
/// python: def ordered_steps(**overrides)
pub fn r_ordered_steps() -> pyo3::PyResult<()> { todo!("port operator1/features/steps.py::ordered_steps") }

