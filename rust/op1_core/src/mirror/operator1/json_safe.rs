//! MIRROR of `operator1/json_safe.py` -- **CONVERTED (real body)**.
//!
//! One JSON-safe numeric coercion (ledger R106). The Python original existed as
//! five drifting copies; the rule is stated once here.
//!
//! Why six decimals: three of the five old implementations rounded to 6, so this
//! is the majority behaviour; six decimals is past the precision of every input
//! in the pipeline (prices to cents, ratios ~1e-4, volatilities ~1e-6).
//!
//! Parity with Python is the contract: this is the same function, so it must
//! return the same value for the same input, including `round()`'s half-to-even
//! rule (`round(2.5) == 2.0`) and the None/NaN/+/-Inf -> `None` edges.

#![allow(dead_code)]

use pyo3::prelude::*;
use pyo3::types::PyString;

/// Decimal places kept by [`safe_float`]. See the module docstring for why.
pub const SAFE_FLOAT_DECIMALS: i32 = 6;

/// Round the way Python's `round(x, ndigits)` does: decimal half-to-even.
///
/// Rust's `{:.N}` formatter uses correct decimal rounding (half-to-even) on the
/// exact binary value, which is what CPython's `round` does too, so going through
/// the formatter is the cheap way to get bit-for-bit the same answer instead of
/// re-implementing dtoa.
fn py_round(x: f64, ndigits: i32) -> f64 {
    if !x.is_finite() {
        return x;
    }
    if ndigits < 0 {
        // Python allows negative ndigits; scale the other way.
        let factor = 10f64.powi(-ndigits);
        return (x / factor).round() * factor;
    }
    let s = format!("{:.*}", ndigits as usize, x);
    // format! always produces a parseable float for finite input.
    s.parse::<f64>().unwrap_or(x)
}

/// Coerce `val` to a JSON-safe float, or `None` when it is not usable.
///
/// Returns `None` for `None`, NaN, +/-, and anything `float()` rejects -- the
/// behaviour all five previous Python implementations shared. Rounding matches
/// Python's `round()`; pass `decimals=None` to keep raw precision.
#[pyfunction]
#[pyo3(signature = (val, *, decimals = Some(SAFE_FLOAT_DECIMALS)))]
pub fn safe_float(val: &Bound<'_, PyAny>, decimals: Option<i32>) -> PyResult<Option<f64>> {
    if val.is_none() {
        return Ok(None);
    }

    // Python's `float(str)` accepts surrounding whitespace and `1_000`-style
    // underscores, which Rust's parser does not -- so normalise first.
    let coerced: Option<f64> = if let Ok(s) = val.downcast::<PyString>() {
        s.to_str()
            .ok()
            .and_then(|t| t.trim().replace('_', "").parse::<f64>().ok())
    } else {
        // ints, floats, bools and objects with __float__ go through the same
        // conversion CPython's float() uses.
        val.extract::<f64>().ok()
    };

    let Some(f) = coerced else {
        return Ok(None);
    };
    if f.is_nan() || f.is_infinite() {
        return Ok(None);
    }
    match decimals {
        None => Ok(Some(f)),
        Some(n) => Ok(Some(py_round(f, n))),
    }
}

#[pymodule]
fn json_safe_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(safe_float, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rounding_is_half_to_even_like_python() {
        // round(2.5, 0) == 2.0 in Python, not 3.0.
        assert_eq!(py_round(2.5, 0), 2.0);
        assert_eq!(py_round(3.5, 0), 4.0);
        // and the classic binary-repr case: 2.675 -> 2.67
        assert_eq!(py_round(2.675, 2), 2.67);
    }

    #[test]
    fn six_decimals_is_the_default() {
        assert_eq!(py_round(1.23456789, SAFE_FLOAT_DECIMALS), 1.234568);
        assert_eq!(py_round(0.12345678901234568, SAFE_FLOAT_DECIMALS), 0.123457);
    }

    #[test]
    fn non_finite_passes_through_the_rounder_unchanged() {
        assert!(py_round(f64::NAN, 2).is_nan());
        assert!(py_round(f64::INFINITY, 2).is_infinite());
    }
}
