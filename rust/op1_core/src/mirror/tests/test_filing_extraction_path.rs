//! MIRROR of `tests/test_filing_extraction_path.py`.
//! The live Tier-2 path is the fuzzy parser, not the LLM extractor (R161).
//! 
//! `try_filing_extraction` is the entry point every Tier-2 client calls. Its docstring
//! used to describe step 3 as "Extracts structured data via **LLMFilingExtractor**", and
//! its `llm_client` parameter as "If None, uses a shared module-level client (created
//! once, reused across threads)". Measured 2026-12-20 with an AST scan of the function:
//! 
//! * the only extraction call is `_try_fuzzy_extraction` -> `extract_financials_from_pdf`
//!   (camelot-py + pdfplumber + fuzzy matching, **no LLM**);
//! * **`llm_client` is never referenced** (params: ticker, market_id, statement_type,
//!   llm_client; referenced: the first three);
//! * `LLMFilingExtractor` appears only in docstrings in this module (zero code refs);
//! * `_get_shared_llm_client` (`:2418`) has **0 callers** anywhere in the tree;
//! * all five call sites pass `llm_client=None`, one commenting "Will use factory
//!   default" -- no factory default is ever consulted.
//! 
//! The docstring was corrected and the parameter marked unread; the parameter itself was
//! left in place because five clients pass it by keyword and removing it is a
//! cross-module signature change with no defect behind it.
//!
//! STATUS: scaffolded stub. Conversion in progress (plan B, file-for-file).

#![allow(dead_code, unused_variables)]

use pyo3::prelude::*;

/// python: def _function(name)
pub fn r__function() -> pyo3::PyResult<()> { todo!("port tests/test_filing_extraction_path.py::_function") }

/// The recorded truth: one extraction call, and it is the fuzzy PDF parser.
/// python: def test_the_extraction_path_calls_the_fuzzy_parser_not_an_llm()
pub fn r_test_the_extraction_path_calls_the_fuzzy_parser_not_an_llm() -> pyo3::PyResult<()> { todo!("port tests/test_filing_extraction_path.py::test_the_extraction_path_calls_the_fuzzy_parser_not_an_llm") }

/// RECORDED, not fixed: the parameter is accepted and ignored.
/// python: def test_the_llm_client_parameter_is_still_unread()
pub fn r_test_the_llm_client_parameter_is_still_unread() -> pyo3::PyResult<()> { todo!("port tests/test_filing_extraction_path.py::test_the_llm_client_parameter_is_still_unread") }

/// The docstring promised a shared client; the helper exists and nothing calls it.
/// python: def test_the_shared_llm_client_helper_is_still_uncalled()
pub fn r_test_the_shared_llm_client_helper_is_still_uncalled() -> pyo3::PyResult<()> { todo!("port tests/test_filing_extraction_path.py::test_the_shared_llm_client_helper_is_still_uncalled") }

/// The claim that was wrong, checked on the summary line (the body quotes it).
/// python: def test_the_docstring_does_not_name_the_llm_extractor_as_the_step()
pub fn r_test_the_docstring_does_not_name_the_llm_extractor_as_the_step() -> pyo3::PyResult<()> { todo!("port tests/test_filing_extraction_path.py::test_the_docstring_does_not_name_the_llm_extractor_as_the_step") }

/// python: def test_the_parameter_docstring_says_it_is_unread()
pub fn r_test_the_parameter_docstring_says_it_is_unread() -> pyo3::PyResult<()> { todo!("port tests/test_filing_extraction_path.py::test_the_parameter_docstring_says_it_is_unread") }

