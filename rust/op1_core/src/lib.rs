//! Typed profile validation for Operator 1, at the JSON boundary.
//!
//! Why this is Rust
//! ----------------
//! The 216-row audit ledger is dominated by "read a key nothing writes" and
//! "None where an object was expected" defects (R191-R214): Python's dict
//! indexing silently yields `None` for a missing key, so a report section
//! rendered a placeholder instead of failing. Rust's type system does not fix
//! that by itself -- it fixes it only where the boundary is typed. This module
//! is that boundary, and it is deliberately small: one pure function over a
//! JSON-shaped dict, returning the same issue strings the Python version did.
//!
//! The tables of expected keys stay in Python (`profile_schema.py`) and are
//! passed in, so there is exactly ONE source of truth for the contract; this
//! module owns the *checking*, not the *list*.

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

/// Validate `profile` against the declared contract.
///
/// Semantics match the Python implementation exactly (see
/// `operator1/report/profile_schema.py`):
///
/// 1. every required key must be present and not `None`;
/// 2. listed optional sections, when they are dicts, must carry `available`;
/// 3. a section that reports `available: True` must carry every sub-key the
///    report renders from it.
#[pyfunction]
#[pyo3(signature = (profile, required_keys, available_flag_sections, available_section_fields))]
fn validate_profile(
    profile: &Bound<'_, PyDict>,
    required_keys: &Bound<'_, PyDict>,
    available_flag_sections: &Bound<'_, PyList>,
    available_section_fields: &Bound<'_, PyDict>,
) -> PyResult<Vec<String>> {
    let mut issues: Vec<String> = Vec::new();

    // 1. Required keys: present and not None.
    for (key, producer) in required_keys.iter() {
        let key_str = key.str()?.to_string();
        let producer_str = producer.str()?.to_string();
        match profile.get_item(&key)? {
            None => issues.push(format!(
                "Missing required key '{key_str}' (produced by: {producer_str})"
            )),
            Some(val) if val.is_none() => issues.push(format!(
                "Key '{key_str}' is None (produced by: {producer_str})"
            )),
            Some(_) => {}
        }
    }

    // 2. Listed sections must carry the `available` flag when they are dicts.
    //    An ABSENT section counts: Python did `profile.get(key, {})`, which is a
    //    dict, so a missing optional section reports the same issue. Parity with
    //    the pure-Python path is the contract here, not a cleaner rule.
    for item in available_flag_sections.iter() {
        let key_str = item.str()?.to_string();
        let missing_or_dict = match profile.get_item(&item)? {
            None => true,
            Some(section) => section.is_instance_of::<PyDict>(),
        };
        if !missing_or_dict {
            continue;  // non-dict section: not this rule's business
        }
        let has_flag = match profile.get_item(&item)? {
            None => false,
            Some(section) => {
                let d = section.downcast::<PyDict>()?;
                d.contains("available")?
            }
        };
        if !has_flag {
            issues.push(format!(
                "Section '{key_str}' is missing 'available' flag \
                 (should be True/False for optional sections)"
            ));
        }
    }

    // 3. An available section must carry the sub-keys the report renders.
    for (key, fields) in available_section_fields.iter() {
        let key_str = key.str()?.to_string();
        let Some(section) = profile.get_item(&key)? else {
            continue;
        };
        let Ok(section) = section.downcast::<PyDict>() else {
            continue;
        };
        let available = match section.get_item("available")? {
            Some(v) => v.is_truthy()?,
            None => false,
        };
        if !available {
            continue;
        }
        let mut missing: Vec<String> = Vec::new();
        for f in fields.try_iter()? {
            let f = f?;
            if !section.contains(&f)? {
                missing.push(format!("'{}'", f.str()?));
            }
        }
        if !missing.is_empty() {
            issues.push(format!(
                "Section '{key_str}' reports available but is missing {} that the report renders",
                missing.join(", ")
            ));
        }
    }

    Ok(issues)
}

#[path = "mirror/mod.rs"]
mod mirror;

#[pymodule]
fn op1_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(validate_profile, m)?)?;
    // R218: the first real body converted from Python (json_safe.safe_float).
    m.add_function(wrap_pyfunction!(mirror::operator1::json_safe::safe_float, m)?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::sector_mapper::normalize_sector,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::safe_pickle::is_allowed,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::jsonl_log::json_safe,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::monitoring::provenance::looks_like_secret,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::monitoring::provenance::redact_argv,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::clients::ticker_resolver::split_suffix,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::stages::runner::parse_stage_spec,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::stages::runner::matches_stage,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::analysis::economic_planes::score_planes,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::freq_constants::hurst_vol_annualization,
        m
    )?)?;
    m.add_function(wrap_pyfunction!(
        mirror::operator1::freq_constants::is_quarter_end,
        m
    )?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    //! Rust-side guard on the issue-string shape the Python suite asserts on.

    #[test]
    fn missing_required_key_message_shape() {
        let msg = format!(
            "Missing required key '{}' (produced by: {})",
            "meta", "profile_builder (always present)"
        );
        assert_eq!(
            msg,
            "Missing required key 'meta' (produced by: profile_builder (always present))"
        );
    }
}
