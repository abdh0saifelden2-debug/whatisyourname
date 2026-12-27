"""R287: fifty-third contract -- `llm_base.get_system_prompt` and `get_task_temperature`.

Two config readers. Both docstrings state their rule:

* `get_system_prompt(task_type)`: "Composes: base_system_prompt + task-specific overlay.
  Returns empty string if config is not available (graceful fallback)."
* `get_task_temperature(task_type)`: "Get the enforced temperature for a task type, or
  None for default."

Measured: the config holds `base_system_prompt` (1500 chars) and one overlay per task
(`report_generation` -> 3274 chars total); `temperature_defaults` maps
`report_generation: 0.2`, `data_extraction: 0.0`, `macro_mapping: 0.3`, ...; an unknown
task yields the base prompt alone and a **None** temperature (not the `default: 0.5`
entry, which is keyed `"default"`, not returned for a missing task).

The discriminating case is the compose: a body returning only the base prompt for a known
task would pass "returns a non-empty string" and drop the overlay.
"""

from __future__ import annotations

from operator1.clients.llm_base import (
    _load_system_prompts,
    get_system_prompt,
    get_task_temperature,
)
from operator1.contracts import Contract, ContractViolation, checked

_CONFIG = _load_system_prompts()
_BASE = _CONFIG.get("base_system_prompt", "")
_TASKS = tuple(k for k in _CONFIG if k not in ("base_system_prompt", "temperature_defaults"))


def _ensures_system_prompt(args, kwargs, result) -> bool:
    task_type = args[0] if args else kwargs.get("task_type", "")
    if not isinstance(result, str):
        return False
    if not result:
        # the graceful fallback is only valid when there is no base and no overlay
        return not _BASE and not (task_type and _CONFIG.get(task_type))
    # the base prompt is always part of a composed prompt
    if _BASE and _BASE not in result:
        return False
    # a known task's overlay is included
    overlay = _CONFIG.get(task_type, "") if task_type else ""
    return not overlay or overlay in result


PROMPT_CONTRACT = Contract(
    name="get_system_prompt",
    requires=None,
    ensures=_ensures_system_prompt,
    cases=(("",), ("report_generation",), ("no_such_task",)),
)


def test_the_prompt_contract_holds():
    assert PROMPT_CONTRACT.check(get_system_prompt) == len(PROMPT_CONTRACT.cases)


def test_the_base_prompt_is_present_in_every_composition():
    for task in ("", *_TASKS):
        got = get_system_prompt(task)
        assert _BASE in got, task


def test_a_task_overlay_is_appended_to_the_base():
    """The discriminating case: a known task gets MORE than the base prompt."""
    base = get_system_prompt("")
    overlay = get_system_prompt("report_generation")
    assert len(overlay) > len(base), "the task overlay was not appended"
    assert _CONFIG["report_generation"] in overlay


def test_an_unknown_task_yields_the_base_prompt_alone():
    assert get_system_prompt("no_such_task") == get_system_prompt("")


def test_the_temperature_follows_the_config_table():
    defaults = _CONFIG.get("temperature_defaults", {})
    for task, expected in defaults.items():
        if task == "default":
            continue
        assert get_task_temperature(task) == float(expected), task


def test_an_unknown_or_empty_task_has_no_enforced_temperature():
    """`None` for default -- not the `default: 0.5` entry."""
    assert get_task_temperature("no_such_task") is None
    assert get_task_temperature("") is None
    assert _CONFIG.get("temperature_defaults", {}).get("default") == 0.5


def test_the_contract_refuses_two_broken_bodies():
    def base_only(task_type=""):
        """Never appends the overlay: a task-specific prompt silently degrades."""
        return _BASE

    def drops_the_base(task_type=""):
        """Returns only the overlay: the shared instructions are gone."""
        return _CONFIG.get(task_type, "")

    for broken in (base_only, drops_the_base):
        try:
            PROMPT_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_system_prompt, PROMPT_CONTRACT)
    assert _BASE in wrapped("report_generation")
    assert getattr(wrapped, "__wrapped__", None) is get_system_prompt
