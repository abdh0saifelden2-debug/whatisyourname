"""R241: what CI does NOT run, pinned so the gap cannot become invisible.

Measured when this was written: no workflow builds the Rust extension
(`rust/op1_core`). `grep -rn "cargo\\|maturin\\|op1_core" .github/workflows/` finds
nothing, and the single "rust" hit in `network.yml` is the word "trust" in a comment.
The test job does `pip install -r requirements.txt`, then two pytest passes.

The consequence is concrete: every test that reaches the extension uses
`pytest.importorskip("op1_core")` -- R218's parity tests, R221's wiring test, R222/224/
225/226's parity tests, and the Rust halves of R235 and R240. On the runner those are
**skipped, not failed**, so "CI is green" does not mean the port works. Measured with
`sys.modules["op1_core"] = None` over the nine contract/parity files: 109 passed,
15 skipped.

This file is a documented gap, not a fix. It asserts the gap is KNOWN (the workflow
says so in a comment) and that the two facts which make it matter are still true:

* the parity tests still demand the extension (so they really do skip), and
* the extension is still the PRIMARY path (so a port-only regression really matters).

If someone adds a build step, the first test fails and forces this file to be
updated -- the gap being closed is a real improvement, and the guard should record
that rather than silently continuing to describe a gap that no longer exists.
"""

from __future__ import annotations

import pathlib

_REPO = pathlib.Path(__file__).resolve().parent.parent
_WORKFLOWS = _REPO / ".github" / "workflows"


def _test_workflow() -> str:
    return (_WORKFLOWS / "tests.yml").read_text(encoding="utf-8")


def test_no_workflow_builds_the_rust_extension_yet():
    """The measured gap. If this starts failing, the gap was closed: update this file."""
    builders = []
    for path in _WORKFLOWS.glob("*.yml"):
        # Only real command lines count: the R241 comment in tests.yml NAMES cargo and
        # maturin while explaining that they are absent, and a check that read comments
        # would report the explanation of the gap as the closing of it (measured -- it
        # did, on the first run of this very test).
        lines = [
            ln
            for ln in path.read_text(encoding="utf-8").splitlines()
            if not ln.lstrip().startswith("#")
        ]
        text = "\n".join(lines)
        builders.extend(
            f"{path.name}: {needle!r}"
            for needle in ("cargo ", "maturin", "op1_core")
            if needle in text
        )
    assert builders == [], (
        "a workflow now builds the Rust extension - good; then remove the "
        "LEDGER R241 comment in tests.yml and delete this test: " + ", ".join(builders)
    )


def test_the_workflow_states_the_r241_gap():
    """The gap must be visible in the file it is about, not only in the ledger."""
    text = _test_workflow()
    assert "LEDGER R241" in text
    assert "are SKIPPED, not failed" in text or "SKIPPED, not failed" in text
    assert "109 passed, 15 skipped" in text, "the measured skip count must be recorded"


def test_the_parity_tests_still_require_the_extension():
    """If these stopped using importorskip, they would fail loudly instead of skipping --
    which is a different (also acceptable) world; the R241 comment would then be wrong."""
    handoff = (_REPO / "tests" / "test_report_producer_handoff.py").read_text(encoding="utf-8")
    assert 'pytest.importorskip("op1_core")' in handoff
    planes = (_REPO / "tests" / "test_contracts_economic_planes.py").read_text(encoding="utf-8")
    assert 'pytest.importorskip("op1_core")' in planes


def test_the_extension_is_still_the_primary_path():
    """R241 only matters while the port is primary: prove the Python fallback is guarded
    by `if _rust is not None` and comes AFTER the Rust call in at least one module."""
    json_safe = (_REPO / "operator1" / "json_safe.py").read_text(encoding="utf-8")
    assert "rust_extension()" in json_safe
    assert json_safe.index("_rust.safe_float") < json_safe.index("math.isnan"), (
        "the Rust call must return before the Python body"
    )
