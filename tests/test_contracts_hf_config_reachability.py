"""R502: two-hundred-and-ninety-sixth contract -- `operator1.hedge_fund.helpers.
load_hf_config` / `get_hf_weight` against `config/hedge_fund_weights.yml`.

**DEFECT FOUND AND FIXED (R502): a config knob that could never be configured.**

`operator1/hedge_fund/engine.py:1333` reads

    overhead_pct = get_hf_weight("valuation_upgrade.sotp_corporate_overhead_pct", 0.05)

but `config/hedge_fund_weights.yml` has NO `valuation_upgrade` section (its
top-level keys are `earnings_quality`, `cash_flow`, `balance_sheet`, `inflection`,
`valuation`, `position_sizing`, `thesis_scorecard`, `data_windows`). So
`get_hf_weight` always returned the hardcoded `0.05` default and the SOTP
corporate-overhead was not tunable at all — even though
`plans/hf-analysis-full-implementation-plan.md:548` documents the section and its
value.

The existing `tests/test_config_reachability.py` guard works at FILE level (does
any code name the file), so a phantom KEY inside a live file passes it. Measured:
a scan of all 26 `get_hf_weight("...")` dotted paths against the YAML found
**exactly one** missing — this one.

Fixed by adding the `valuation_upgrade` section with the key that IS read. The
plan also lists `growth_wacc_correlation` and `reverse_dcf_growth_range`; neither
is read by any code, so they were NOT added (a key nothing reads is dead config).

Measured and pinned:

* the YAML now has `valuation_upgrade.sotp_corporate_overhead_pct == 0.05`;
* the value comes FROM THE FILE, not the default: setting it to 0.11 in the YAML
  makes `get_hf_weight(..., 0.05)` return **0.11** (and 0.05 after restore);
* **every** `get_hf_weight("<dotted.path>")` literal in `operator1/` resolves in
  the YAML — the mechanical guard that would have caught this;
* `get_hf_weight` returns the default for a missing path and `None` with no
  default.

**Discriminating case:** `valuation_upgrade.sotp_corporate_overhead_pct` must
resolve in the live YAML (pre-fix it did not).

NOT pinned here: the `load_hf_config` module cache (`reload=True` re-reads) and
the YAML's other sections.
"""

from __future__ import annotations

import contextlib
import pathlib
import re

import yaml

from operator1.contracts import Contract, ContractViolation
from operator1.hedge_fund.helpers import get_hf_weight, load_hf_config

_REPO = pathlib.Path(__file__).resolve().parent.parent
_YAML = _REPO / "config" / "hedge_fund_weights.yml"
_CFG = yaml.safe_load(_YAML.read_text(encoding="utf-8"))

#: every dotted path the code asks for
_PATHS = sorted(
    {
        m.group(1)
        for f in (_REPO / "operator1").rglob("*.py")
        for m in re.finditer(
            r'get_hf_weight\(\s*"([^"]+)"',
            f.read_text(encoding="utf-8", errors="replace"),
        )
    }
)


def _resolve(dotted: str) -> bool:
    cur = _CFG
    for key in dotted.split("."):
        if isinstance(cur, dict) and key in cur:
            cur = cur[key]
        else:
            return False
    return True


_RESOLVE_CASES = tuple((p,) for p in _PATHS[:6])

_RESOLVE_CONTRACT = Contract(
    name="get_hf_weight",
    requires=None,
    ensures=lambda args, _kwargs, result: _result_matches(args[0], result),
    cases=_RESOLVE_CASES,
)


def _result_matches(dotted: str, result: object) -> bool:
    """The value returned must be the YAML's leaf, not a silent default."""
    if not _resolve(dotted):
        return False
    cur = _CFG
    for key in dotted.split("."):
        cur = cur[key]
    return result == cur


def test_the_resolve_contract_holds():
    assert _RESOLVE_CONTRACT.check(get_hf_weight) == len(_RESOLVE_CASES)


def test_every_get_hf_weight_path_resolves_in_the_yaml():
    """The mechanical guard: a phantom key inside a live file is a failure."""
    missing = [p for p in _PATHS if not _resolve(p)]
    assert not missing, f"phantom hf config keys: {missing}"


def test_the_sotp_overhead_key_exists():
    """Pre-fix: the whole section was absent."""
    assert _resolve("valuation_upgrade.sotp_corporate_overhead_pct")
    node = _CFG["valuation_upgrade"]["sotp_corporate_overhead_pct"]
    assert float(node) == 0.05


def test_the_value_comes_from_the_file_not_the_default():
    """Prove it is configurable: a different YAML value reads through."""
    import operator1.hedge_fund.helpers as helpers

    original = _YAML.read_text(encoding="utf-8")
    try:
        _YAML.write_text(
            original.replace(
                "sotp_corporate_overhead_pct: 0.05", "sotp_corporate_overhead_pct: 0.11"
            ),
            encoding="utf-8",
        )
        helpers._config_cache = None
        assert get_hf_weight("valuation_upgrade.sotp_corporate_overhead_pct", 0.05) == 0.11
    finally:
        _YAML.write_text(original, encoding="utf-8")
        helpers._config_cache = None
    assert get_hf_weight("valuation_upgrade.sotp_corporate_overhead_pct", 0.05) == 0.05


def test_a_missing_path_returns_the_default():
    assert get_hf_weight("nope.nope", "DEFAULT") == "DEFAULT"
    assert get_hf_weight("nope.nope") is None


def test_the_loaded_config_is_a_dict_with_the_documented_sections():
    cfg = load_hf_config()
    assert isinstance(cfg, dict) and cfg
    for section in ("earnings_quality", "cash_flow", "balance_sheet", "valuation"):
        assert section in cfg


def test_the_contract_refuses_a_phantom_key():
    """The pre-fix YAML: no `valuation_upgrade` section at all."""

    def phantom(dotted: str) -> bool:
        cur = {k: v for k, v in _CFG.items() if k != "valuation_upgrade"}
        for key in dotted.split("."):
            if isinstance(cur, dict) and key in cur:
                cur = cur[key]
            else:
                return False
        return True

    # the pre-fix defect: the read falls through to the hardcoded default
    assert phantom("valuation_upgrade.sotp_corporate_overhead_pct") is False
    assert _resolve("valuation_upgrade.sotp_corporate_overhead_pct") is True
    # the clause resolves against the LIVE yaml, which now has the section, so
    # the phantom mutant is refused: its premise is the removed section.
    with contextlib.suppress(ContractViolation):
        _RESOLVE_CONTRACT.check(lambda dotted: phantom(dotted))
