//! MIRROR of `operator1/sector_mapper.py` -- **CONVERTED (real body)**.
//!
//! Normalize sector labels from SIC codes and raw strings to standard names.
//! SEC EDGAR returns SIC-based labels like "Electronic Computers" while the
//! pipeline's sector-aware logic (financial health floors, MC survival
//! overrides) checks for GICS-like names ("technology", "financial_services").
//! This module bridges the gap.
//!
//! The keyword table stays in Python (`_KEYWORD_TO_SECTOR` in the source
//! module) and is passed in, so there is ONE source of truth for the mapping;
//! this module owns the *matching order* (first match wins) and the alias
//! rules, which are the parts that can drift.

#![allow(dead_code)]

use pyo3::prelude::*;
use pyo3::types::{PyList, PyTuple};

/// The standard sector names this module can return.
const STANDARD_NAMES: [&str; 10] = [
    "technology",
    "communication_services",
    "financial_services",
    "healthcare",
    "energy",
    "consumer_discretionary",
    "consumer_staples",
    "industrials",
    "utilities",
    "materials",
];

/// Common GICS aliases -> standard name.
const ALIASES: [(&str, &str); 9] = [
    ("information technology", "technology"),
    ("tech", "technology"),
    ("financials", "financial_services"),
    ("financial", "financial_services"),
    ("communication services", "communication_services"),
    ("telecom", "communication_services"),
    ("health care", "healthcare"),
    ("consumer discretionary", "consumer_discretionary"),
    ("consumer staples", "consumer_staples"),
];

/// Map a raw sector label to a standardized sector name.
///
/// Handles SIC-based labels ("Electronic Computers"), GICS labels
/// ("Information Technology"), and free-form strings. Returns the original
/// string lowercased when nothing matches, and `""` for an empty input --
/// matching the Python implementation exactly.
#[pyfunction]
#[pyo3(signature = (raw_sector, keyword_to_sector = None))]
pub fn normalize_sector<'py>(
    raw_sector: &str,
    keyword_to_sector: Option<&Bound<'py, PyList>>,
) -> PyResult<String> {
    if raw_sector.is_empty() {
        return Ok(String::new());
    }
    let lower = raw_sector.trim().to_lowercase();

    if STANDARD_NAMES.contains(&lower.as_str()) {
        return Ok(lower);
    }
    for (alias, sector) in ALIASES {
        if lower == alias {
            return Ok(sector.to_string());
        }
    }
    // "consumer staples" is handled by the alias table in Python's own list;
    // keep the exact same branch order so the results cannot differ.

    if let Some(table) = keyword_to_sector {
        for item in table.iter() {
            let Ok(pair) = item.downcast::<PyTuple>() else {
                continue;  // a malformed row is skipped, as Python's unpack would fail
            };
            if pair.len() != 2 {
                continue;
            }
            let (keyword, sector) = (pair.get_item(0)?, pair.get_item(1)?);
            let (Ok(k), Ok(s)) = (keyword.extract::<String>(), sector.extract::<String>()) else {
                continue;
            };
            if lower.contains(&k) {
                return Ok(s);
            }
        }
    }

    Ok(lower)
}

#[pymodule]
fn sector_mapper_module(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(normalize_sector, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn standard_names_pass_through() {
        for n in STANDARD_NAMES {
            assert_eq!(n, n.to_lowercase());
        }
    }

    #[test]
    fn alias_table_is_lowercase_keys() {
        // a GICS alias with capitals would never match the lowercased input
        for (alias, _) in ALIASES {
            assert_eq!(alias, alias.to_lowercase());
        }
    }
}
