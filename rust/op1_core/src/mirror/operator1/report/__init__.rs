//! MIRROR of `operator1/report/__init__.py`.
//! Report generation modules (profile builder, Gemini report).
//! 
//! Public API:
//!     - ``build_company_profile``: T7.1 -- aggregate all pipeline outputs
//!       into a single JSON profile.
//!     - ``generate_report``: T7.2 -- produce a Markdown report (via Gemini
//!       or a local fallback template), optional charts, and optional PDF.
//!     - ``generate_charts``: standalone chart generator for cache data.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

// no functions or classes in operator1/report/__init__.py (data / re-export module)
