"""Tests for the component registry.

The registry only earns its place if it is the *single* source of truth. The
tests here are mostly about that: that a duplicate registration is refused
(rather than silently overwriting, which is how two declarations drift apart),
that lookup gives a useful error, and that the legacy module-level names are
*dictionaries derived from the registry* rather than an independent copy.
"""

from __future__ import annotations

import pytest

from operator1.registry import Component, Registry


def _component(name: str = "demo", **kw) -> Component:
    defaults = {
        "name": name,
        "call": lambda data, **_: data,
        "input_kind": "cache",
    }
    defaults.update(kw)
    return Component(**defaults)


# --------------------------------------------------------------------------
# Registration
# --------------------------------------------------------------------------


def test_register_and_get_round_trip():
    reg = Registry()
    comp = _component("fit_ets", input_kind="series")

    reg.register(comp)

    assert reg.get("fit_ets") is comp
    assert "fit_ets" in reg
    assert len(reg) == 1


def test_duplicate_registration_is_refused():
    """A silent overwrite is how two declarations of one model drift apart."""
    reg = Registry()
    reg.register(_component("fit_ets"))

    with pytest.raises(ValueError) as excinfo:
        reg.register(_component("fit_ets"))

    assert "already registered" in str(excinfo.value)


def test_unknown_name_error_suggests_close_matches():
    reg = Registry()
    reg.register(_component("fit_ets"))
    reg.register(_component("fit_garch"))

    with pytest.raises(KeyError) as excinfo:
        reg.get("fit_etss")

    message = str(excinfo.value)
    assert "fit_etss" in message
    assert "Did you mean" in message
    assert "fit_ets" in message


def test_unknown_name_with_no_resemblance_has_no_suggestion():
    reg = Registry()
    reg.register(_component("fit_ets"))

    with pytest.raises(KeyError) as excinfo:
        reg.get("zzzzzzzzzz")

    assert "Did you mean" not in str(excinfo.value)


# --------------------------------------------------------------------------
# Queries
# --------------------------------------------------------------------------


def test_names_are_sorted_and_filterable():
    reg = Registry()
    reg.register(_component("b", input_kind="cache"))
    reg.register(_component("a", input_kind="series"))
    reg.register(_component("c", input_kind="none"))

    assert reg.names() == ["a", "b", "c"]
    assert reg.names(kind="series") == ["a"]
    assert reg.names(kind="cache") == ["b"]
    assert reg.names(kind="none") == ["c"]


def test_components_are_sorted_by_name():
    reg = Registry()
    reg.register(_component("z"))
    reg.register(_component("a"))

    assert [c.name for c in reg.components()] == ["a", "z"]


def test_iteration_yields_components():
    reg = Registry()
    reg.register(_component("a"))
    assert [c.name for c in reg] == ["a"]


def test_contains_rejects_non_strings():
    reg = Registry()
    reg.register(_component("a"))
    assert 1 not in reg
    assert None not in reg


# --------------------------------------------------------------------------
# Component defaults and metadata
# --------------------------------------------------------------------------


def test_component_defaults_are_conservative():
    comp = _component()

    assert comp.slow is False, "nothing should be slow unless declared"
    assert comp.stateful is False
    assert comp.expected_model_name is None
    assert comp.description == ""


def test_component_is_frozen():
    """Immutable so a registration cannot be mutated behind the registry's back."""
    from dataclasses import FrozenInstanceError

    comp = _component()
    with pytest.raises(FrozenInstanceError):
        comp.name = "other"  # type: ignore[misc]


def test_call_adapter_receives_data_and_kwargs():
    captured = {}

    def adapter(data, **kwargs):
        captured["data"] = data
        captured["kwargs"] = kwargs
        return "result"

    reg = Registry()
    reg.register(_component("m", call=adapter))

    out = reg.get("m").call([1, 2, 3], n_forecast=5)

    assert out == "result"
    assert captured["data"] == [1, 2, 3]
    assert captured["kwargs"] == {"n_forecast": 5}
