"""The deep-probe step detail must be reachable on the health tab (R138).

`health_check` records a `steps` list per probed market — `step_name`, `method`, `passed`,
`latency_ms`, `detail`, `error` — and R134 made it survive serialisation into
`cache/wrapper_health.json`. After R134 the data is there, but `_render_market_table`
renders only the summary columns (Pattern / Deep Probe / Drift), so the detail that says
*why* a market is `restructured` or `waf_blocked` was shown nowhere.

`_render_probe_steps` renders it behind a collapsed expansion. It needs a NiceGUI context,
so the tests here are properties of the row-building rule and of the wiring, and they say
so rather than pretending to render.
"""

from __future__ import annotations

import ast
import pathlib

_REPO = pathlib.Path(__file__).resolve().parent.parent
_DASHBOARD = _REPO / "dashboard.py"


def _func(name: str) -> ast.FunctionDef:
    tree = ast.parse(_DASHBOARD.read_text(encoding="utf-8"))
    return next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


def test_the_renderer_exists_and_is_called_from_the_health_tab():
    """Defined AND called — an uncalled renderer is the dead surface R138 removed."""
    src = _DASHBOARD.read_text(encoding="utf-8")
    assert "def _render_probe_steps(" in src
    assert "_render_probe_steps(markets)" in src, "the health tab no longer calls it"


def test_the_renderer_reads_the_l4_deep_probe_and_its_steps():
    """It must read the same payload `_health_card` does, or it renders nothing."""
    body = ast.unparse(_func("_render_probe_steps"))
    assert "L4_deep" in body
    assert "steps" in body
    assert "step_name" in body


def test_the_renderer_is_collapsed_and_renders_nothing_when_no_steps():
    """Collapsed behind an expansion, and silent for an older report without probes."""
    body = ast.unparse(_func("_render_probe_steps"))
    assert "expansion" in body, "the step table is not collapsed"
    assert "if not rows:" in body, "an empty report must render nothing"


def test_the_step_keys_match_the_probe_result_fields():
    """The keys the renderer reads must be the fields `ProbeStepResult` actually has."""
    fields = {
        "step_name",
        "method",
        "passed",
        "latency_ms",
        "detail",
        "error",
    }
    body = ast.unparse(_func("_render_probe_steps"))
    for key in ("step_name", "method", "passed", "latency_ms"):
        assert key in body, f"renderer no longer reads {key}"
    # and the probe dataclass still carries them
    probes_src = (_REPO / "operator1" / "monitoring" / "wrapper_probes.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(probes_src)
    cls = next(
        n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == "ProbeStepResult"
    )
    declared = {f.target.id for f in cls.body if isinstance(f, ast.AnnAssign)}
    assert fields <= declared, (
        f"ProbeStepResult lost fields the renderer reads: {fields - declared}"
    )
