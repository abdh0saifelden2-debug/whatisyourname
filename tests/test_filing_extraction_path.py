"""The live Tier-2 path is the fuzzy parser, not the LLM extractor (R161).

`try_filing_extraction` is the entry point every Tier-2 client calls. Its docstring
used to describe step 3 as "Extracts structured data via **LLMFilingExtractor**", and
its `llm_client` parameter as "If None, uses a shared module-level client (created
once, reused across threads)". Measured 2026-12-20 with an AST scan of the function:

* the only extraction call is `_try_fuzzy_extraction` -> `extract_financials_from_pdf`
  (camelot-py + pdfplumber + fuzzy matching, **no LLM**);
* **`llm_client` is never referenced** (params: ticker, market_id, statement_type,
  llm_client; referenced: the first three);
* `LLMFilingExtractor` appears only in docstrings in this module (zero code refs);
* `_get_shared_llm_client` (`:2418`) has **0 callers** anywhere in the tree;
* all five call sites pass `llm_client=None`, one commenting "Will use factory
  default" -- no factory default is ever consulted.

The docstring was corrected and the parameter marked unread; the parameter itself was
left in place because five clients pass it by keyword and removing it is a
cross-module signature change with no defect behind it.
"""

from __future__ import annotations

import ast
import pathlib

_REPO = pathlib.Path(__file__).resolve().parents[1]
_MODULE = _REPO / "operator1" / "clients" / "filing_discoverer.py"


def _function(name: str) -> ast.FunctionDef:
    tree = ast.parse(_MODULE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"{name} not found in {_MODULE.name} -- the scan is wrong")


def test_the_extraction_path_calls_the_fuzzy_parser_not_an_llm():
    """The recorded truth: one extraction call, and it is the fuzzy PDF parser."""
    fn = _function("try_filing_extraction")
    calls = {ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)}
    assert "_try_fuzzy_extraction" in calls, (
        "the live extraction path no longer calls the fuzzy parser: re-measure R161"
    )
    llm_calls = [c for c in calls if "llm" in c.lower()]
    assert not llm_calls, (
        f"the path now makes LLM calls ({llm_calls}): re-measure R161 and update the docstring"
    )


def test_the_llm_client_parameter_is_still_unread():
    """RECORDED, not fixed: the parameter is accepted and ignored.

    Fails the moment someone actually uses it, which is exactly when the docstring's
    "NOT READ" note must be revised.
    """
    fn = _function("try_filing_extraction")
    params = [a.arg for a in fn.args.args]
    assert "llm_client" in params, "the parameter was removed: update R161 and the callers"

    loaded = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    assert "llm_client" not in loaded, (
        "llm_client is now read: remove the 'NOT READ' note and describe the real behaviour"
    )


def test_the_shared_llm_client_helper_is_still_uncalled():
    """The docstring promised a shared client; the helper exists and nothing calls it."""
    names: list[str] = []
    for path in list((_REPO / "operator1").rglob("*.py")):
        if path == _MODULE:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "_get_shared_llm_client" in text:
            names.append(str(path.relative_to(_REPO)))
    assert not names, (
        f"the shared LLM client is now used by {names}: re-measure R161, the promised "
        "fallback is real now"
    )


def test_the_docstring_does_not_name_the_llm_extractor_as_the_step():
    """The claim that was wrong, checked on the summary line (the body quotes it)."""
    import inspect

    import operator1.clients.filing_discoverer as fd

    summary = inspect.getdoc(fd.try_filing_extraction).splitlines()[0]
    assert "fuzzy" in summary.lower(), f"the summary should name the real parser, got {summary!r}"
    assert "LLM extraction" not in summary

    doc = inspect.getdoc(fd.try_filing_extraction)
    assert "extract_financials_from_pdf" in doc, "the real parser must be named in the body"
    assert "No LLM is used" in doc


def test_the_parameter_docstring_says_it_is_unread():
    import inspect

    import operator1.clients.filing_discoverer as fd

    doc = inspect.getdoc(fd.try_filing_extraction)
    assert "NOT READ" in doc, "the llm_client note was removed; is it really read now?"
    assert "created once, reused across threads" not in doc, (
        "the false promise about a shared client is back"
    )
