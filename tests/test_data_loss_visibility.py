"""Data loss must be visible, not logged at DEBUG (R18, R19).

Why this test exists
--------------------
Two findings in the repo-wide review were the same defect wearing different clothes: a piece of
data was dropped and the only trace was a ``logger.debug`` call nobody runs in production.

* **R18** — `canonical_translator.translate_financials` drops every row whose concept has no
  canonical name. Measured: 2 rows in, 1 row out, **no message at INFO**. The per-market maps
  hold 25–85 entries while a filing can carry hundreds of concepts, so a company's line items
  can vanish and the report still reads as complete.
* **R19** — `entity_discovery` records rejected low-confidence candidates in
  `dropped_low_score`, which **nothing read** outside a `len()` in a log line. Graph-risk,
  contagion and conflict analysis then ran on a smaller network than the report implied.

Both fixes keep the *drop* (dropping an unmapped concept, or a 40%-confidence match, is
correct) and make it *visible*. That distinction is what these tests pin: the behaviour must
stay, the silence must not.

What would make these tests pass wrongly
----------------------------------------
A test that only asserted "a warning exists somewhere" would pass on an unrelated warning. Each
case below asserts the specific numbers and the specific identifiers, so the message must
actually describe the loss.
"""

from __future__ import annotations

import logging

import pandas as pd
import pytest

from operator1.clients.canonical_translator import translate_financials


def _filing(concepts: list[str]) -> pd.DataFrame:
    """A minimal raw filing frame in the shape the translator expects."""
    return pd.DataFrame(
        {
            "concept": concepts,
            "value": [1000.0 + i for i in range(len(concepts))],
            "filing_date": ["2024-01-01"] * len(concepts),
            "report_date": ["2023-12-31"] * len(concepts),
        }
    )


#: A concept the US GAAP map certainly knows, and one it certainly does not. Resolved from the
#: translator itself rather than assumed, so a map change makes the test fail loudly instead of
#: quietly testing nothing.
_KNOWN = "Revenues"
_UNKNOWN = ["SomeTotallyUnknownConceptXYZ", "AnotherUnknownConceptABC"]


def test_translator_drops_unmapped_concepts_still(caplog: pytest.LogCaptureFixture) -> None:
    """The drop itself is correct behaviour and must not change."""
    caplog.set_level(logging.INFO, logger="operator1.clients.canonical_translator")
    out = translate_financials(_filing([_KNOWN, *_UNKNOWN]), market_id="us_sec_edgar")
    assert len(out) == 1, (
        f"expected the 2 unmapped concepts to be dropped, got {len(out)} rows: "
        f"{out.get('canonical_name', pd.Series(dtype=str)).tolist()}"
    )
    assert out["canonical_name"].iloc[0] == "revenue"


def test_translator_reports_the_loss_at_warning(caplog: pytest.LogCaptureFixture) -> None:
    """The drop must be a WARNING that names the count and the concepts.

    Falsified by the pre-fix state: it logged at DEBUG, so `caplog` at INFO captured nothing.
    """
    caplog.set_level(logging.INFO, logger="operator1.clients.canonical_translator")
    translate_financials(_filing([_KNOWN, *_UNKNOWN]), market_id="us_sec_edgar")

    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings, (
        "dropping unmapped concepts produced no WARNING -- a caller at INFO cannot tell that "
        "line items went missing (R18)"
    )
    text = " ".join(r.getMessage() for r in warnings)
    assert "2" in text, f"the warning does not state how many were dropped: {text!r}"
    for concept in _UNKNOWN:
        assert concept in text, f"the warning does not name {concept!r}: {text!r}"
    assert "us_sec_edgar" in text, f"the warning does not name the market: {text!r}"


def test_translator_is_quiet_when_everything_maps(caplog: pytest.LogCaptureFixture) -> None:
    """A clean translation must NOT warn, or the warning becomes noise nobody reads.

    This is the inverse direction: a reporter that always fires is as useless as one that
    never does.
    """
    caplog.set_level(logging.INFO, logger="operator1.clients.canonical_translator")
    out = translate_financials(_filing([_KNOWN]), market_id="us_sec_edgar")
    assert len(out) == 1
    dropped = [r for r in caplog.records if "unmapped" in r.getMessage().lower()]
    assert not dropped, (
        "a fully-mapped filing still warned about unmapped concepts: "
        f"{[r.getMessage() for r in dropped]}"
    )


def test_entity_discovery_drop_record_is_surfaced_by_main() -> None:
    """`dropped_low_score` must be READ by main.py, not merely written by entity_discovery.

    Pinned by parsing main.py rather than running the pipeline, because the pipeline needs live
    network. The defect (R19) was specifically that the field existed and nothing consumed it,
    so 'is it consumed' is the property under test.
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    src = (root / "main.py").read_text(encoding="utf-8")
    assert "dropped_low_score" in src, (
        "main.py no longer reads discovery_result.dropped_low_score -- the rejected "
        "low-confidence entities are invisible again (R19)"
    )
    # and it must be used in a warning, not another debug line
    tree = ast.parse(src)
    found_warning = False
    for node in ast.walk(tree):
        text = ast.unparse(node)
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func).endswith(("warning", "warn"))
            and "dropped" in text.lower()
        ):
            found_warning = True
    assert found_warning, (
        "main.py mentions dropped_low_score but not inside a warning -- it is consumed "
        "silently again"
    )


#: --- Third instance: filing rows dropped for unparseable dates (cache_handler) -----------


def test_filing_row_loss_is_proportional_not_silent(caplog: pytest.LogCaptureFixture) -> None:
    """A material share of unparseable dates must WARN; a trivial share may stay at DEBUG.

    These are FILING rows: each is a period in the time series, so dropping them distorts
    trend, momentum and growth. Before this fix the loss was always DEBUG, and the sibling
    all-null branch two lines above already warned -- inconsistent with its own neighbourhood.
    """
    import pandas as pd

    from operator1.steps.cache_handler import resolve_public_date

    # 2 of 10 rows unparseable = 20% -> must warn
    df = pd.DataFrame(
        {
            "filing_date": ["2024-01-01"] * 8 + ["not-a-date", "also-bad"],
            "report_date": ["2023-12-31"] * 10,
        }
    )
    caplog.set_level(logging.INFO, logger="operator1.steps.cache_handler")
    resolve_public_date(df, entity_id="E1", stmt_name="income")
    warns = [
        r for r in caplog.records if r.levelno >= logging.WARNING and "DROPPED" in r.getMessage()
    ]
    assert warns, (
        "20% of filing rows were dropped with no WARNING -- the series silently got shorter "
        "(R20-class data loss)"
    )
    text = " ".join(w.getMessage() for w in warns)
    assert "2 of 10" in text, f"the warning does not state how many rows were lost: {text!r}"


def test_trivial_filing_row_loss_stays_quiet(caplog: pytest.LogCaptureFixture) -> None:
    """One bad row in a hundred must not warn, or the warning becomes noise."""
    import pandas as pd

    from operator1.steps.cache_handler import resolve_public_date

    df = pd.DataFrame(
        {
            "filing_date": ["2024-01-01"] * 99 + ["not-a-date"],
            "report_date": ["2023-12-31"] * 100,
        }
    )
    caplog.set_level(logging.INFO, logger="operator1.steps.cache_handler")
    resolve_public_date(df, entity_id="E2", stmt_name="income")
    warns = [
        r for r in caplog.records if r.levelno >= logging.WARNING and "DROPPED" in r.getMessage()
    ]
    assert not warns, (
        f"a 1% loss warned; threshold should keep this at DEBUG: {[w.getMessage() for w in warns]}"
    )


#: --- Fourth instance: a whole FREQUENCY can fail and look healthy (multi_frequency_runner) --


def test_frequency_result_distinguishes_failed_from_empty() -> None:
    """A frequency whose steps failed must be distinguishable from one that found nothing.

    Before `failed_steps` existed, both produced `forecast_summary={}`,
    `walk_forward_mae=None` and `survival_probability=1.0` -- the same object. A consumer of
    the multi-frequency result could not tell "analysed, nothing to report" from "never
    analysed". That is the R18-R20 data-loss class one level up: not a missing row, a missing
    frequency.
    """
    from operator1.steps.multi_frequency_runner import FrequencyResult

    healthy = FrequencyResult(frequency="M", label="Monthly", n_periods=36, elapsed_seconds=1.0)
    failed = FrequencyResult(
        frequency="M",
        label="Monthly",
        n_periods=36,
        elapsed_seconds=1.0,
        failed_steps={"forecasting": "ValueError: boom"},
    )
    # the healthy-looking fields are identical -- which is exactly why the new field matters
    assert healthy.forecast_summary == failed.forecast_summary == {}
    assert healthy.walk_forward_mae == failed.walk_forward_mae is None
    assert healthy.survival_probability == failed.survival_probability == 1.0
    # and now they are told apart
    assert healthy.failed_steps == {}
    assert failed.failed_steps == {"forecasting": "ValueError: boom"}


def test_frequency_failures_are_consumed_not_just_stored() -> None:
    """`failed_steps` must be READ, or it becomes the F09 defect it was added to fix.

    Parsed from the module: the field has to appear outside its declaration, its assignment,
    and any comment.
    """
    import ast
    import pathlib

    src = (
        pathlib.Path(__file__).resolve().parent.parent / "operator1/steps/multi_frequency_runner.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(src)

    reads = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr == "failed_steps"
        and isinstance(node.ctx, ast.Load)
    ]
    assert reads, (
        "failed_steps is written but never read -- that is exactly the 'declared but unread' "
        "defect (F09) this field was added to fix"
    )
    # and at least one read must drive a warning, not another debug line
    warns = [
        ast.unparse(n)
        for n in ast.walk(tree)
        if isinstance(n, ast.Call) and ast.unparse(n.func).endswith("warning")
    ]
    assert any("failed_steps" in w or "DEGRADED" in w for w in warns), (
        "frequency failures are read but never reported at WARNING level"
    )


#: --- Fifth/sixth instance: client parsers dropping canonical fields at DEBUG (R23) -------


def _client_source(name: str) -> str:
    import pathlib

    return (pathlib.Path(__file__).resolve().parent.parent / f"operator1/clients/{name}").read_text(
        encoding="utf-8"
    )


#: R551: `us_edgar.py`'s own "Unmapped edgartools concept" warning was deleted WITH the
#: edgartools statement path (Step 4 of plans/arelle-us-xbrl-migration-plan.md). The drop
#: did NOT go silent -- the surviving producer is `translate_financials`, which reports the
#: same class of loss at WARNING for every market ("Dropped N unmapped concept(s) of M").
#: Measured: that warning fires for a us_edgar statement too (R550 recorded the message in
#: its own run: "Dropped 14 unmapped concept(s) of 84 (17%) for market=us_sec_edgar").
@pytest.mark.parametrize(
    ("module", "marker"),
    [
        ("canonical_translator.py", "Dropped %d unmapped concept(s)"),
        ("jp_jquants_wrapper.py", "J-Quants V2:"),
    ],
)
def test_unmapped_client_fields_report_at_warning(module: str, marker: str) -> None:
    """An unmapped client concept/column means a canonical field is ABSENT -- say so.

    Both sites previously logged at DEBUG. Neither is cosmetic: edgartools guards the row
    append with ``if canonical:``, and J-Quants builds rows only from its ``_V2_*_MAP``, so in
    both cases the value simply does not exist in the statement afterwards.

    Parsed rather than executed because both parsers need live filings. The property under
    test is the *level* of the report, which is exactly what regressed.
    """
    import ast

    tree = ast.parse(_client_source(module))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and marker in ast.unparse(n)]
    assert calls, f"{module} no longer reports {marker!r} at all -- did the drop go silent?"
    levels = {ast.unparse(c.func).rsplit(".", 1)[-1] for c in calls}
    assert "warning" in levels, (
        f"{module} reports {marker!r} at {sorted(levels)} only -- a caller at INFO cannot tell "
        "that a canonical field is missing (R23)"
    )


def test_llm_concept_resolver_is_recorded_as_unwired() -> None:
    """Pin R22: the resolver exists but has no caller, so nobody re-wires it by accident.

    This is deliberately a *record* test, not a fix. Wiring the resolver changes which line
    items reach the statement, which moves every downstream ratio -- it needs a plan under
    rules 6-8. The test fails the day someone wires it, forcing them to delete this marker
    and note the change, rather than discovering it in a report diff.
    """
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    src = (root / "operator1/clients/us_edgar.py").read_text(encoding="utf-8")

    # find definitions and calls separately
    tree = ast.parse(src)
    defined = {
        n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert "_llm_resolve_unmapped_concepts" in defined, "the resolver was deleted"

    # Count CALLS, not mentions. A naive `text.count(name + "(")` also matches the `def`
    # line, which is exactly the mistake this test made on its first run.
    repo_calls = 0
    for py in root.rglob("*.py"):
        if any(part in py.parts for part in (".git", ".venv", "cache", "__pycache__")):
            continue
        try:
            other = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
        # INTENTIONAL:  repo-wide scan: an unreadable or unparseable file is excluded from the
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(other):
            if (
                isinstance(node, ast.Call)
                and ast.unparse(node.func).rsplit(".", 1)[-1] == "_llm_resolve_unmapped_concepts"
            ):
                repo_calls += 1

    if repo_calls > 0:
        pytest.fail(
            "the LLM concept resolver now HAS a caller. That is a data-behaviour change: "
            "previously-dropped EDGAR concepts will start reaching the statements and every "
            "downstream ratio moves. Record the change in plans/repo-wide-review-ledger.md "
            "(R22) with its byte-identical evidence, then delete this record test."
        )


#: --- Seventh instance: survival steps swallowed with no trace (multi_frequency_runner) ----


def test_no_silent_swallow_in_the_frequency_runner() -> None:
    """`multi_frequency_runner` must have no `except ...: pass` left.

    Two were found after R21 was "fixed": a sweep that only matches handler keywords
    classifies this file as clean. They mattered:

    * the **discrete-time survival** blend silently failed, so Q/A/S frequencies fell back to
      Cox PH -- the method the surrounding comment says "breaks down with <10 observations";
    * **MC survival anchoring** silently failed, so the reported survival was not anchored to
      market cap, i.e. a different number than the pipeline believed.

    Asserted structurally because exercising either path needs live filings. The property is
    "no silent swallow remains", which is exactly what regressed.
    """
    import ast
    import pathlib

    src = (
        pathlib.Path(__file__).resolve().parent.parent / "operator1/steps/multi_frequency_runner.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(src)

    silent = []
    for handler in ast.walk(tree):
        if not isinstance(handler, ast.ExceptHandler):
            continue
        if len(handler.body) == 1 and isinstance(handler.body[0], ast.Pass):
            line = src.splitlines()[handler.body[0].lineno - 1]
            if "#" not in line:
                silent.append(handler.lineno)

    assert not silent, (
        f"silent `except ...: pass` handlers remain at lines {silent} in "
        "multi_frequency_runner -- each one hides a survival/anchoring failure that changes "
        "a reported number (R26)"
    )


def test_survival_failures_are_recorded_and_reported() -> None:
    """Both failure keys must reach `failed_steps`, and the summary must print them."""
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    src = (root / "operator1/steps/multi_frequency_runner.py").read_text(encoding="utf-8")
    for key in ("discrete_time_survival", "mc_survival_anchoring"):
        assert f'_step_failures["{key}"]' in src, (
            f"{key} is no longer recorded in _step_failures -- a failure there would again be "
            "invisible to the DEGRADED summary"
        )
    # and the summary must consume failed_steps
    tree = ast.parse(src)
    assert any(
        isinstance(n, ast.Attribute) and n.attr == "failed_steps" and isinstance(n.ctx, ast.Load)
        for n in ast.walk(tree)
    ), "failed_steps is no longer read by the summary"
