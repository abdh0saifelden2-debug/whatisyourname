//! MIRROR of `operator1/freq_constants.py` -- **CONVERTED: the Hurst-corrected
//! volatility annualisation and the quarter-end predicate**.
//!
//! Frequency-aware constants for the multi-frequency pipeline. Converted here
//! are the two pieces with real arithmetic/decisions:
//!
//! * `get_hurst_vol_annualization` -- `periods_per_year ** H`, with H clamped to
//!   [0.1, 0.9]. Standard `sqrt(T)` scaling assumes i.i.d. returns (H=0.5);
//!   persistent series (H>0.5) scale faster and mean-reverting ones slower, so
//!   `T^H` replaces `T^0.5`. This is the factor that R215 found mislabelled, so
//!   the formula is worth one typed place.
//! * `is_quarter_end` -- the four financial period ends (Mar 31 / Jun 30 /
//!   Sep 30 / Dec 31). The CLI's `--end-date` guard uses it so a scripted run
//!   is not silently more permissive than the dashboard's picker.
//!
//! The tables (`PERIODS_PER_YEAR`, `QUARTER_END_DAYS`) stay in Python and are
//! passed in, so the constants have one source of truth.

#![allow(dead_code)]

use pyo3::prelude::*;
use pyo3::types::PyDict;

/// Hurst-corrected volatility annualization factor: `periods_per_year ** H`.
///
/// `hurst` is clamped to `[0.1, 0.9]` for numerical safety, matching Python.
#[pyfunction]
#[pyo3(signature = (hurst, periods_per_year))]
pub fn hurst_vol_annualization(hurst: f64, periods_per_year: i64) -> f64 {
    let h = hurst.clamp(0.1, 0.9);
    (periods_per_year as f64).powf(h)
}

/// True when `(month, day)` is one of the four financial period ends.
///
/// The period ends are passed in as the Python `QUARTER_END_DAYS` mapping.
#[pyfunction]
pub fn is_quarter_end(month: u32, day: u32, quarter_end_days: &Bound<'_, PyDict>) -> PyResult<bool> {
    for (_q, val) in quarter_end_days.iter() {
        let Ok(pair) = val.downcast::<pyo3::types::PyTuple>() else {
            continue;
        };
        if pair.len() != 2 {
            continue;
        }
        let (m, d) = (pair.get_item(0)?, pair.get_item(1)?);
        if m.extract::<u32>()? == month && d.extract::<u32>()? == day {
            return Ok(true);
        }
    }
    Ok(false)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn h_is_clamped() {
        // 0.5 reduces to sqrt(T); the clamps stop an absurd exponent.
        let v = hurst_vol_annualization(0.5, 252);
        assert!((v - 252f64.sqrt()).abs() < 1e-9);
        assert_eq!(hurst_vol_annualization(0.0, 252), hurst_vol_annualization(0.1, 252));
        assert_eq!(hurst_vol_annualization(5.0, 252), hurst_vol_annualization(0.9, 252));
    }

    #[test]
    fn persistence_scales_faster_than_random_walk() {
        assert!(hurst_vol_annualization(0.7, 252) > 252f64.sqrt());
        assert!(hurst_vol_annualization(0.3, 252) < 252f64.sqrt());
    }
}
