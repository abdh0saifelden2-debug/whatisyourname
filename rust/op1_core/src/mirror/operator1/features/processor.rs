//! MIRROR of `operator1/features/processor.py`.
//! A declared contract for the feature-compute layer.
//! 
//! The 21 ``compute_*`` functions in this package grew without one, and measurement
//! shows three separate inconsistencies:
//! 
//! * **Return shape** — three kinds: a ``DataFrame`` (``compute_behavioral_signals``),
//!   a ``(DataFrame, Result)`` tuple (``compute_macro_quadrant``), and a bare
//!   ``None`` for "nothing to do" (8 modules; ``options_signals`` alone has 19 such
//!   returns).
//! * **Input** — 17 take the cache frame as the first argument; **4 do not**: they
//!   are pure computations over other inputs (``compute_supply_chain_stress``,
//!   ``compute_product_weighted_conflict_exposure``, ``compute_linked_aggregates``,
//!   ``compute_relative_metrics``).
//! * **Properties** — nothing declares whether a step mutates its input, or whether
//!   it may run at inference time. A caller cannot tell from a signature, which is
//!   the same class of defect as reading a column no writer produces: a convention
//!   everything believes and nothing checks.
//! 
//! This module gives the layer a name, a shape, and two honest properties. It is
//! modelled on Qlib's ``Processor`` (``apply`` / ``readonly`` / ``is_for_infer``),
//! which is deliberately narrow for exactly this reason.
//! 
//! Design notes
//! ------------
//! ``Processor`` is a **Protocol**, not an ABC, because the existing functions must
//! be adopted without editing them: a 21-signature refactor would couple this work
//! to the ``main.py``/``backtest_runner.py`` parity problem. New code should
//! subclass :class:`BaseStep` instead, which *does* enforce the contract.
//! 
//! ``FnStep`` carries an ``on_result`` sink. Qlib's ``Processor`` returns a single
//! object because Qlib's processors produce no side results; ours do
//! (``MacroQuadrantResult`` and friends are consumed downstream). Adopting the
//! protocol without a sink would silently drop half of what those functions return.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// A named step over the cache frame.
pub struct Processor {
    // TODO: fields from the Python implementation
}

impl Processor {
    /// python: def apply(self, cache)
    pub fn r_apply(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::Processor.apply") }
    /// python: def readonly(self)
    pub fn r_readonly(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::Processor.readonly") }
    /// python: def is_for_infer(self)
    pub fn r_is_for_infer(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::Processor.is_for_infer") }
}

/// ABC for *new* steps, so the contract is enforced rather than assumed.
pub struct BaseStep {
    // TODO: fields from the Python implementation
}

impl BaseStep {
    /// python: def apply(self, cache)
    pub fn r_apply(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::BaseStep.apply") }
    /// python: def readonly(self)
    pub fn r_readonly(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::BaseStep.readonly") }
    /// python: def is_for_infer(self)
    pub fn r_is_for_infer(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::BaseStep.is_for_infer") }
    /// python: def __call__(self, cache)
    pub fn r___call__(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::BaseStep.__call__") }
}

/// A step's side result, captured so it is not lost when the frame passes on.
pub struct StepResult {
    // TODO: fields from the Python implementation
}

/// Adapt an existing ``compute_*`` function to the :class:`Processor` shape.
pub struct FnStep {
    // TODO: fields from the Python implementation
}

impl FnStep {
    /// python: def _supplied_names(self)
    pub fn r__supplied_names(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep._supplied_names") }
    /// python: def missing_io(self)
    pub fn r_missing_io(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep.missing_io") }
    /// python: def missing_required(self)
    pub fn r_missing_required(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep.missing_required") }
    /// python: def degraded_fields(self)
    pub fn r_degraded_fields(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep.degraded_fields") }
    /// python: def apply(self, cache)
    pub fn r_apply(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep.apply") }
    /// python: def readonly(self)
    pub fn r_readonly(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep.readonly") }
    /// python: def is_for_infer(self)
    pub fn r_is_for_infer(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep.is_for_infer") }
    /// python: def __call__(self, cache)
    pub fn r___call__(&self) -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::FnStep.__call__") }
}

/// True when *fn*'s first parameter is the cache frame.
/// python: def is_cache_transformer(fn)
pub fn r_is_cache_transformer() -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::is_cache_transformer") }

/// Apply *steps* in order, returning the frame and any side results.
/// python: def run_steps(cache, steps, provide, tolerate, monitor)
pub fn r_run_steps() -> pyo3::PyResult<()> { todo!("port operator1/features/processor.py::run_steps") }

