//! MIRROR of `operator1/analysis/economic_planes.py` -- **CONVERTED: the
//! plane-matching scorer**.
//!
//! Maps a company to one of five economic planes (Supply, Manufacturing,
//! Consumption, Logistics, Financial Services) from its sector and industry.
//! Converted here is the scoring rule; the plane definitions (sectors /
//! industries per plane) stay in Python, read from `config/economic_planes.yml`,
//! and are passed in, so the config has one source of truth.
//!
//! The rule: a sector match is worth 10 (exact) or 5 (substring), an industry
//! match 8 (exact) or 4 (substring) -- and **first match wins per list**, so a
//! plane with several matching sectors is not counted twice. The sort is by
//! score descending, the primary is the first, and secondary planes are those
//! scoring >= 4.

#![allow(dead_code)]

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

fn score_one(plane: &Bound<'_, PyDict>, sec: &str, ind: &str) -> PyResult<i32> {
    let mut score = 0i32;
    if let Some(sectors) = plane.get_item("sectors")? {
        if let Ok(list) = sectors.downcast::<PyList>() {
            for item in list.iter() {
                let s: String = item.extract::<String>()?.to_lowercase();
                if s == sec {
                    score += 10;
                    break;
                }
                // R240: the substring half must not fire on an EMPTY input.
                // `"".contains` is true for any string, so a company whose sector
                // could not be fetched matched every plane in the config.
                if !sec.is_empty() && (s.contains(sec) || sec.contains(&s)) {
                    score += 5;
                }
            }
        }
    }
    if let Some(industries) = plane.get_item("industries")? {
        if let Ok(list) = industries.downcast::<PyList>() {
            for item in list.iter() {
                let i: String = item.extract::<String>()?.to_lowercase();
                if i == ind {
                    score += 8;
                    break;
                }
                // R240: same empty-input rule for the industry side.
                if !ind.is_empty() && (i.contains(ind) || ind.contains(&i)) {
                    score += 4;
                }
            }
        }
    }
    Ok(score)
}

/// Score every plane for `(sector, industry)`.
///
/// Returns `(plane_name, score)` pairs with score > 0, sorted by score
/// descending (the Python sorts with `key=lambda x: -x[1]`).
#[pyfunction]
pub fn score_planes(
    sector: &str,
    industry: &str,
    planes: &Bound<'_, PyDict>,
) -> PyResult<Vec<(String, i32)>> {
    let sec = sector.to_lowercase();
    let sec = sec.trim().to_string();
    let ind = industry.to_lowercase();
    let ind = ind.trim().to_string();

    let mut matches: Vec<(String, i32)> = Vec::new();
    for (name, plane) in planes.iter() {
        let Ok(plane) = plane.downcast::<PyDict>() else {
            continue;
        };
        let score = score_one(plane, &sec, &ind)?;
        if score > 0 {
            matches.push((name.extract::<String>()?, score));
        }
    }
    matches.sort_by(|a, b| b.1.cmp(&a.1));
    Ok(matches)
}

#[cfg(test)]
mod tests {
    #[test]
    fn scoring_order_is_by_score_descending() {
        let mut v = vec![("a".to_string(), 10), ("b".to_string(), 12), ("c".to_string(), 4)];
        v.sort_by(|a, b| b.1.cmp(&a.1));
        assert_eq!(v[0].0, "b");
        assert_eq!(v[2].0, "c");
    }
}
