//! MIRROR of `operator1/stages/runner.py` -- **CONVERTED: stage-spec parsing**.
//!
//! Converted here are the two pure string rules that decide which sub-stages a
//! `--stage` argument selects: `_parse_stage_spec` and `_matches_stage`.
//!
//! The matching rule looks trivial and has one trap: it is a **dotted prefix**
//! test, not a plain `startswith`. `spec="3"` must match `3.1` but NOT `30`,
//! and `spec="7.4"` must match `7.4.0`. `sub_id.startswith(stage_spec)` alone
//! would match `30` for spec `3` -- so the dot is part of the rule, and it is
//! stated once here.

#![allow(dead_code)]

use pyo3::prelude::*;

/// Parse a stage spec like '3', '4.1', '3-6', 'all'.
///
/// Returns `(start, end)` where each is a stage/sub-stage ID or `None`.
#[pyfunction]
pub fn parse_stage_spec(spec: &str) -> (Option<String>, Option<String>) {
    let spec = spec.trim();
    if spec == "all" {
        return (None, None);
    }
    if let Some((a, b)) = spec.split_once('-') {
        return (Some(a.trim().to_string()), Some(b.trim().to_string()));
    }
    (Some(spec.to_string()), Some(spec.to_string()))
}

/// Check if a sub-stage ID matches a stage spec.
///
/// `spec="3"` matches `3.1`, `3.2`; `spec="3.1"` matches only `3.1`;
/// `spec="7.4"` matches `7.4.0`, `7.4.1`. The dot is required so `3` does not
/// match `30`.
#[pyfunction]
pub fn matches_stage(sub_id: &str, stage_spec: &str) -> bool {
    sub_id == stage_spec || sub_id.starts_with(&format!("{stage_spec}."))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn range_spec_splits_on_the_first_dash() {
        assert_eq!(
            parse_stage_spec("3-6"),
            (Some("3".to_string()), Some("6".to_string()))
        );
        assert_eq!(parse_stage_spec("all"), (None, None));
        assert_eq!(
            parse_stage_spec("4.1"),
            (Some("4.1".to_string()), Some("4.1".to_string()))
        );
    }

    #[test]
    fn dotted_prefix_does_not_match_a_longer_number() {
        assert!(matches_stage("3.1", "3"));
        assert!(!matches_stage("30", "3"));
        assert!(matches_stage("7.4.0", "7.4"));
        assert!(matches_stage("3.1", "3.1"));
        assert!(!matches_stage("3.2", "3.1"));
    }
}
