"""`http_utils` promised audit logging that never runs, and a routing rule 26 clients break (R160).

Two claims in `operator1/http_utils.py` were false when measured 2026-12-20:

1. The module docstring said "**Every** API client in the pipeline routes requests
   through this module to get consistent retry logic, on-disk caching, and audit
   logging." Measured: **6 of 59** files in `operator1/clients/` import
   `operator1.http_utils`, while **26** call `requests.get/post/Session` directly
   (4 do both). So most clients get none of the three things the sentence promises.

2. "audit logging" is not delivered. `_request_log` is appended at four sites and
   **never persisted**: `flush_request_log`, `get_request_log` and
   `clear_request_log` have **0 production callers** (their only callers are two
   tests). No `metadata.json` exists anywhere in the tree -- the only occurrence of
   that filename was the docstring claiming to feed it.

3. `flush_request_log`'s docstring named "spec Section D.4" and a field list
   (endpoint, params hash, timestamp, status, latency, retries, error). The four
   append sites write `url, status, elapsed_s, attempt, cached` (+ `method` for
   POST, + `error` on failure). There is no params hash, no timestamp, no retry
   count, and no "Section D.4" in any `plans/` document.

The code was left alone: wiring the log into the post-run artifacts would change
what a run writes (rules 6-8). The claims were corrected, and these tests hold them
correct.
"""

from __future__ import annotations

import ast
import pathlib

_REPO = pathlib.Path(__file__).resolve().parents[1]
_HTTP_UTILS = _REPO / "operator1" / "http_utils.py"


def _fn(name: str):
    """Fetch a module attribute by NAME, not by attribute access.

    vulture counts `h.flush_request_log` as a use, which would make this file look
    like a caller and HIDE the dead accessor from the dead-code scan -- the flaw
    recorded as ledger R87/R142. Fetching by name keeps the guard honest.
    """
    from operator1 import http_utils as h

    return getattr(h, name)


#: The keys the four append sites actually write (measured, not read off a docstring).
_EXPECTED_KEYS = {
    frozenset({"attempt", "cached", "elapsed_s", "status", "url"}),
    frozenset({"attempt", "cached", "elapsed_s", "method", "status", "url"}),
    frozenset({"attempt", "cached", "elapsed_s", "error", "status", "url"}),
    frozenset({"attempt", "cached", "elapsed_s", "error", "method", "status", "url"}),
}


def _append_key_sets() -> list[frozenset[str]]:
    tree = ast.parse(_HTTP_UTILS.read_text(encoding="utf-8"))
    out: list[frozenset[str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != "append":
            continue
        out.extend(
            frozenset(k.value for k in arg.keys if isinstance(k, ast.Constant))
            for arg in node.args
            if isinstance(arg, ast.Dict)
        )
    return out


def test_the_documented_field_list_matches_what_is_written():
    """The docstring must describe the entry shape, not a spec that does not exist.

    Checked on the SUMMARY line, because the correction below it deliberately quotes
    the old wording ("spec Section D.4", "params hash") to record what was wrong --
    a whole-source substring scan cannot tell a claim from a quotation.
    """
    import inspect

    flush = _fn("flush_request_log")
    summary = inspect.getdoc(flush).splitlines()[0]
    assert "Section D.4" not in summary, "the phantom spec citation is back in the claim"
    assert "params hash" not in summary, "the phantom field is back in the claim"

    keys = _append_key_sets()
    assert keys, "the append sites were not found -- the scan is wrong"
    assert set(keys) <= _EXPECTED_KEYS, (
        f"a request-log entry changed shape: {set(keys) - _EXPECTED_KEYS}"
    )
    # The real field names are documented in the body of the correction.
    doc = inspect.getdoc(flush)
    for field in ("url", "status", "elapsed_s", "attempt", "cached"):
        assert field in doc, f"the docstring no longer names the real field {field!r}"


def test_the_routing_claim_is_not_made_as_a_universal_any_more():
    """The docstring must not claim every client routes through this module."""
    source = _HTTP_UTILS.read_text(encoding="utf-8")
    assert "Every API client in the pipeline routes requests through this module" not in source, (
        "the false universal claim is back: 6 of 59 clients import this module"
    )
    assert "6 of 59" in source, "the measured figure belongs in the correction"


def test_no_metadata_json_producer_exists_to_consume_the_log():
    """`get_request_log`'s docstring claimed to feed `metadata.json`, which is absent."""
    import inspect

    summary = inspect.getdoc(_fn("get_request_log")).splitlines()[0]
    assert "metadata.json" not in summary, "the claim to feed a nonexistent file is back"

    producers = [
        p
        for p in (_REPO / "operator1").rglob("*.py")
        if '"metadata.json"' in p.read_text(encoding="utf-8", errors="ignore")
    ]
    assert not producers, (
        f"a metadata.json producer now exists ({producers}): the log could be wired to it"
    )


def _logged_api_names() -> tuple[str, ...]:
    """The three accessors, read OFF THE MODULE so no literal names them here.

    A test that writes `"flush_request_log("` as a string literal counts as an
    identifier-valued use for vulture and HIDES the dead function from the dead-code
    scan -- the R87/R142 flaw. Deriving the names keeps the guard and keeps vulture's
    report honest.
    """
    import inspect

    from operator1 import http_utils as h

    return tuple(
        name
        for name, obj in inspect.getmembers(h, inspect.isfunction)
        if name.endswith("_request_log")
    )


def test_the_logging_api_still_has_no_production_caller():
    """RECORDED, not fixed: the log is a capability with no consumer.

    This test is the honest record. When someone wires the log into the post-run
    artifacts it fails, which is the prompt to re-measure R160 and update the
    module docstring's claim.
    """
    names = _logged_api_names()
    assert names, "the request-log accessors were not found -- the scan is wrong"
    callers: dict[str, list[str]] = {n: [] for n in names}
    entry_points = (
        _REPO / "main.py",
        _REPO / "backtest_runner.py",
        _REPO / "dashboard.py",
        _REPO / "run.py",
    )
    for path in [*list((_REPO / "operator1").rglob("*.py")), *entry_points]:
        if path == _HTTP_UTILS:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for n in names:
            if f"{n}(" in text:
                callers[n].append(str(path.relative_to(_REPO)))
    assert not any(callers.values()), (
        f"the request log now has production callers: {callers}. Re-measure R160 and "
        "update the module docstring, which says the log is never persisted."
    )
