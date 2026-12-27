//! MIRROR of `operator1/jsonl_log.py` -- **CONVERTED: `json_safe`**.
//!
//! Append-only JSON lines with one durability rule. Both the prediction ledger
//! and the model-run log were written to the same policy independently, so this
//! module is that rule in one place.
//!
//! Converted here is `json_safe`: the recursive sanitiser that replaces
//! non-finite floats with `None` so the output is real JSON. `json.dumps` writes
//! bare `NaN`/`Infinity` by default -- accepted by Python and `jq`, but not by a
//! browser's `JSON.parse()` or any strict parser -- and both logs carry
//! "nan when the sample is too small" values by design.
//!
//! Rust is a natural fit for the recursion: `PyAny` downcast decides float vs
//! dict vs sequence explicitly, so the branch that was easy to forget in Python
//! (tuple, nested dict) is a compile-time part of the match.

#![allow(dead_code)]

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyTuple};

/// Replace non-finite floats with `None` so the output is real JSON.
///
/// Recurses into dicts, lists and tuples exactly like the Python original:
/// `None` for NaN/+/-Inf, the value unchanged otherwise (including real `0.0`,
/// which is distinguishable from `None` and survives a round trip).
#[pyfunction]
pub fn json_safe(py: Python<'_>, value: &Bound<'_, PyAny>) -> PyResult<PyObject> {
    if value.is_instance_of::<PyDict>() {
        let src = value.downcast::<PyDict>()?;
        let out = PyDict::new(py);
        for (k, v) in src.iter() {
            out.set_item(k, json_safe(py, &v)?)?;
        }
        return Ok(out.into());
    }
    if value.is_instance_of::<PyList>() {
        let src = value.downcast::<PyList>()?;
        let out = PyList::empty(py);
        for v in src.iter() {
            out.append(json_safe(py, &v)?)?;
        }
        return Ok(out.into());
    }
    if value.is_instance_of::<PyTuple>() {
        // Python returns a *list* for a tuple too (the original's `(list, tuple)`
        // branch returns a list comprehension), so match that, not a tuple.
        let src = value.downcast::<PyTuple>()?;
        let out = PyList::empty(py);
        for v in src.iter() {
            out.append(json_safe(py, &v)?)?;
        }
        return Ok(out.into());
    }
    if value.is_instance_of::<pyo3::types::PyFloat>() {
        let f: f64 = value.extract()?;
        if !f.is_finite() {
            return Ok(py.None());
        }
        return Ok(value.clone().unbind());
    }
    Ok(value.clone().unbind())
}

#[cfg(test)]
mod tests {
    #[test]
    fn finite_check_is_the_whole_rule() {
        assert!(1.0_f64.is_finite());
        assert!(!f64::NAN.is_finite());
        assert!(!f64::INFINITY.is_finite());
    }
}
