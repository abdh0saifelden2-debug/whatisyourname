"""R91: every implemented probe strategy must be dispatched to the market it names.

Each probe's docstring names the market pattern it was written for. A probe that
exists but is registered in no market config is a blind spot inside a RUNNING
diagnostic: the market still reports a populated result, so the failure is silent.
"""

from __future__ import annotations

import ast
import pathlib

from operator1.monitoring.wrapper_probes import _build_probe_configs

_SRC = pathlib.Path("operator1/monitoring/wrapper_probes.py")

#: probe -> market the docstring names. Extracted by hand from each docstring.
_EXPECTED = {
    "_probe_referer": "in_bse",
    "_probe_token": "mx_bmv",
    "_probe_date_window": "hk_hkex",
    "_probe_waf": None,  # names no single market; registered 2026-12-17, see below
}

#: `_probe_waf` was ALSO found unregistered (R92), and it is not a duplicate: it compares a
#: plain request against a curl_cffi one and can therefore report "WAF active, bypass working"
#: vs "no WAF detected" -- information `_probe_waf_curl_cffi` (single-method) cannot produce.
#: It is registered on the WAF-pattern markets below. My earlier count of "10 registrations"
#: was a PREFIX-MATCH error: grepping for `"fn": _probe_waf` also matched
#: `"fn": _probe_waf_curl_cffi`, which is why the gap was invisible in my first pass.


def _registered() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for market, cfg in _build_probe_configs().items():
        for step in cfg["probes"]:
            out.setdefault(step["fn"].__name__, []).append(market)
    return out


def _probe_defs() -> set[str]:
    tree = ast.parse(_SRC.read_text(encoding="utf-8"))
    return {
        n.name
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name.startswith("_probe_")
    }


def test_every_probe_is_registered_somewhere() -> None:
    """A probe defined but never dispatched is dead diagnostic capability."""
    registered = _registered()
    # `_probe_one` is the internal dispatcher, deliberately not a config entry.
    unregistered = sorted(_probe_defs() - set(registered) - {"_probe_one"})
    assert not unregistered, (
        f"{unregistered} are defined but registered in NO market config, so no market can "
        "ever be diagnosed with them while its report still returns populated."
    )


def test_each_named_probe_reaches_the_market_its_docstring_names() -> None:
    registered = _registered()
    for probe, market in _EXPECTED.items():
        if market is None:
            assert registered.get(probe), f"{probe} is registered in no market config"
            continue
        assert market in registered.get(probe, []), (
            f"{probe} names the {market} pattern but is not dispatched to {market}; "
            f"it runs in {registered.get(probe, [])}"
        )
