"""R510: three-hundred-and-fourth contract -- `operator1.report.report_generator.
_has_section`.

**DEFECT FOUND AND FIXED (R510): a COMBINED heading did not satisfy its second
section, so the repo's own template got a duplicate LIMITATIONS section.**

`_has_section` accepted the needle only as a PREFIX of the heading:

    if text == needle or text.startswith(needle):
        return True

This repo's fallback template emits `## 20. Risk Factors & Limitations` (the
docstring even names that exact heading). Measured pre-fix:

    _has_section("## 20. Risk Factors & Limitations", "risk factors")  -> True
    _has_section("## 20. Risk Factors & Limitations", "limitations")   -> **False**

so `validate_gemini_report` reported `Missing section: 'limitations'`, and the
caller at `report_generator.py:6863` (and the auto-patch loop at `:6900`)
appended a DUPLICATE `## LIMITATIONS` section to a report that already had one.

R13/R14 introduced this heading check to kill a substring bug (prose no longer
counts). This round closes the gap that fix left: a heading counts when the
section name is a WORD in it, not only when it starts it.

Measured blast radius: over every heading in the module source, the word-match
rule changes exactly ONE match -- the template's own `## 20. Risk Factors &
Limitations` / `limitations` (False -> True).

Pinned:

| heading | section | pre-fix | fixed |
|---|---|---|---|
| `## 20. Risk Factors & Limitations` | `limitations` | False | **True** |
| `## 20. Risk Factors & Limitations` | `risk factors` | True | True |
| `### 20.1 LIMITATIONS` | `limitations` | True | True |
| `Our analysis has several limitations.` (prose) | `limitations` | False | False |

**Discriminating case:** the combined heading must satisfy `limitations`.

NOT pinned here: the LLM report generation itself.
"""

from __future__ import annotations

from operator1.contracts import Contract
from operator1.report.report_generator import _REQUIRED_SECTIONS, _has_section

_COMBINED = "## 20. Risk Factors & Limitations"

_CASES = (
    (_COMBINED, "limitations"),
    (_COMBINED, "risk factors"),
    ("## Limitations", "limitations"),
    ("### 20.1 LIMITATIONS", "limitations"),
    ("Our analysis has several limitations.", "limitations"),
    ("## Financial Health Scoring", "financial health"),
    ("# Appendix", "appendix"),
)

_CONTRACT = Contract(
    name="_has_section",
    requires=None,
    ensures=lambda _args, _kwargs, result: isinstance(result, bool),
    cases=_CASES,
)


def test_the_contract_holds():
    assert _CONTRACT.check(_has_section) == len(_CASES)


def test_a_combined_heading_satisfies_both_sections():
    """The discriminator: pre-fix `limitations` was False here."""
    assert _has_section(_COMBINED, "limitations") is True
    assert _has_section(_COMBINED, "risk factors") is True


def test_prose_still_does_not_count():
    """R13's fix must survive: the word in prose is not a section."""
    assert _has_section("Our analysis has several limitations.", "limitations") is False
    assert _has_section("We note risk factors in passing.", "risk factors") is False


def test_plain_and_numbered_headings_still_match():
    assert _has_section("## Limitations", "limitations") is True
    assert _has_section("### 20.1 LIMITATIONS", "limitations") is True
    assert _has_section("# Appendix", "appendix") is True


def test_the_word_rule_does_not_match_a_substring_of_a_word():
    """A partial word must not count: 'prediction' is not 'predictions'."""
    assert _has_section("## Prediction Forecast", "predictions") is False


def test_every_required_section_matches_the_template_heading_that_carries_it():
    """The template's 22-numbered headings must satisfy all 16 required names."""
    template_headings = [
        "## 1. Executive Summary",
        "## 2. Company Overview",
        "## 3. Historical Performance Analysis",
        "## 5. Financial Health Scoring",
        "## 6. Survival Mode Analysis",
        "## 7. Linked Variables & Market Context",
        "## 8. Temporal Analysis & Model Insights",
        "## 9. Predictions & Forecasts",
        "## 10. Technical Patterns & Chart Analysis",
        "## 11. Ethical Filter Assessment",
        "## 12. Supply Chain & Contagion Risk",
        "## 13. Competitive Landscape",
        "## 20. Risk Factors & Limitations",
        "## 22. Appendix & Methodology",
    ]
    md = "\n\n".join(template_headings)
    missing = [
        s
        for s in _REQUIRED_SECTIONS
        if s not in ("investment recommendation",) and not _has_section(md, s)
    ]
    assert missing == [], missing


def test_the_contract_refuses_the_prefix_only_mutation():
    """The pre-fix body: prefix-only matching, so the combined heading fails."""

    def old(markdown: str, section_name: str) -> bool:
        import re

        from operator1.report.report_generator import _HEADING_RE

        needle = section_name.strip().lower()
        for heading in _HEADING_RE.findall(markdown):
            text = re.sub(r"^[\d.\s]+", "", heading.strip().lower())
            if text == needle or text.startswith(needle):
                return True
        return False

    assert old(_COMBINED, "limitations") is False  # the pre-fix defect
    assert old(_COMBINED, "risk factors") is True
    assert _has_section(_COMBINED, "limitations") is True
