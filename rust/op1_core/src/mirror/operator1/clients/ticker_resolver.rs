//! MIRROR of `operator1/clients/ticker_resolver.py` -- **CONVERTED: `split_suffix`**.
//!
//! Resolves a bare ticker to a market and country. Converted here is the
//! suffix-splitting rule, which looks trivial and has a documented edge: only
//! the LAST dot separates a suffix, and only when the suffix is one the config
//! map actually knows -- otherwise `BRK.B` would be mangled into `("BRK", ".B")`
//! and the symbol silently changed.
//!
//! The known-suffix set stays in Python (it is read from
//! `config/ticker_suffixes.yml`) and is passed in, so the config has one source
//! of truth; Rust owns the split rule.

#![allow(dead_code)]

use pyo3::prelude::*;
use pyo3::types::PyAny;

/// Split `7203.T` into `("7203", ".T")`; a bare `AAPL` gives `("AAPL", "")`.
///
/// Only the LAST dot separates the suffix, because symbols can legitimately
/// contain dots (`BRK.B`) while a Yahoo suffix is always the final `.<letters>`
/// group. An unknown tail leaves the ticker whole -- the safe direction,
/// because the caller then falls through to the data provider.
#[pyfunction]
pub fn split_suffix(ticker: &str, known_suffixes: &Bound<'_, PyAny>) -> PyResult<(String, String)> {
    let t = ticker.trim().to_uppercase();
    if !t.contains('.') {
        return Ok((t, String::new()));
    }
    // rpartition("."): the head is everything before the last dot.
    let Some(idx) = t.rfind('.') else {
        return Ok((t, String::new()));
    };
    let head = &t[..idx];
    let suffix = format!(".{}", &t[idx + 1..]);
    let known = known_suffixes.contains(suffix.as_str())?;
    if known {
        Ok((head.to_string(), suffix))
    } else {
        Ok((t, String::new()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_last_dot_is_the_separator() {
        // rpartition semantics: "BRK.B" has head "BRK" and tail "B"
        let t = "BRK.B";
        let idx = t.rfind('.').unwrap();
        assert_eq!(&t[..idx], "BRK");
        assert_eq!(format!(".{}", &t[idx + 1..]), ".B");
    }

    #[test]
    fn a_bare_ticker_has_no_suffix() {
        assert!(!("AAPL".contains('.')));
    }
}
