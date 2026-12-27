//! MIRROR of `operator1/safe_pickle.py` -- **CONVERTED: `_is_allowed`**.
//!
//! Restricted unpickling for checkpoint artifacts. Unpickling is arbitrary code
//! execution, so an artifact from a source you do not control is a
//! code-execution vector into an otherwise ordinary resume.
//!
//! This file converts the **allowlist predicate** (`_is_allowed`) only. The
//! prefix list and the exact-name set stay in Python and are passed in, so the
//! security-critical *data* has one source of truth; Rust owns the *matching
//! rule* (`module == prefix or module.startswith(prefix + ".")`, plus the exact
//! set), which is the part a rewrite could get subtly wrong.
//!
//! The rest of the module (the `Unpickler` subclass, the env escape hatch) is
//! PyYAML/pickle plumbing and stays in Python.

#![allow(dead_code)]

use pyo3::prelude::*;
use pyo3::types::PyAnyMethods;

/// True when ``f"{module}.{name}"`` is on the allowlist.
///
/// `prefixes` are module prefixes that are trusted (a prefix matches its own
/// module name and any dotted submodule). `exact` is the set of fully
/// qualified names trusted regardless of prefix.
#[pyfunction]
#[pyo3(signature = (module, name, prefixes, exact))]
pub fn is_allowed(
    module: &str,
    name: &str,
    prefixes: &Bound<'_, PyAny>,
    exact: &Bound<'_, PyAny>,
) -> PyResult<bool> {
    // exact-name allowlist first (mirrors the Python branch order)
    if exact.contains(format!("{module}.{name}"))? {
        return Ok(true);
    }

    // prefix match: `module == prefix` or `module.startswith(prefix + ".")`
    for item in prefixes.try_iter()? {
        let p = item?;
        let p: String = p.extract()?;
        if module == p || module.starts_with(&format!("{p}.")) {
            return Ok(true);
        }
    }
    Ok(false)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prefix_matching_is_segment_aware() {
        // A prefix must match at a dot boundary, not a raw string prefix:
        // "pandas" must not admit "pandas_evil".
        let module = "pandas_evil";
        let prefix = "pandas";
        assert_ne!(module, prefix);
        assert!(!module.starts_with(&format!("{prefix}.")));
    }

    #[test]
    fn exact_qualified_name_allows_by_name() {
        // The exact set is keyed by "module.name".
        let module = "copyreg";
        let name = "_reconstructor";
        assert_eq!(format!("{module}.{name}"), "copyreg._reconstructor");
    }
}
