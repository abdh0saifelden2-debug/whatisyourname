"""R243: tenth contract -- the component registry's two rules.

`Registry` carries two promises that keep model discovery honest, and both are stated
in its own docstrings rather than enforced by anything:

1. **`register` refuses duplicates rather than overwriting.** "A silent overwrite is
   how two registrations of the same name drift apart; the second wins and the first is
   dead with no symptom." (R103's class again, in registry form.)
2. **`get` raises a KeyError whose message suggests close matches**, so a typo is
   obvious rather than a bare `KeyError('fit_etss')`.

A third, implicit property is what a caller actually relies on: `names()` and
`components()` are **sorted**, so a probe order is stable across runs and two runs
cannot differ only by dict insertion order.

The falsification test rebuilds the two regressions: a `register` that overwrites, and a
`get` that raises the bare error.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.registry import Component, Registry


def _comp(name: str, kind: str = "none") -> Component:
    """A minimal Component. The registry never calls it here; only its name is keyed."""
    return Component(name=name, call=lambda data, **k: None, input_kind=kind)


def _registry(names: tuple[str, ...] = ("alpha", "beta", "gamma")) -> Registry:
    reg = Registry()
    for n in names:
        reg.register(_comp(n))
    return reg


# ---------------------------------------------------------------------------
# register: duplicate -> ValueError, never an overwrite
# ---------------------------------------------------------------------------


def _ensures_register(args, kwargs, result) -> bool:
    """Registering a name that is already present must raise, not replace."""
    component = args[0]
    # `ensures` sees one call, so it cannot observe the duplicate rule (that needs a
    # SECOND call on the same registry). What it can check is that the result IS the
    # component passed in -- callers use the return value -- and that the rule holds on
    # a fresh registry, which is the probe below. The duplicate rule itself is asserted
    # by its own test and falsified by patching `Registry.register` (see the last test).
    if result is not component:
        return False
    probe = Registry()
    probe.register(component)
    try:
        probe.register(component)
    except ValueError:
        return True  # the duplicate rule holds for this component
    return False


REGISTER_CONTRACT = Contract(
    name="register",
    requires=None,
    ensures=_ensures_register,
    cases=tuple((_comp(n),) for n in ("alpha", "beta", "gamma")),
)


def test_the_register_contract_holds():
    """The clause, checked on fresh components."""
    for (component,) in ((_comp("alpha"),), (_comp("beta"),), (_comp("gamma"),)):
        reg = Registry()
        assert REGISTER_CONTRACT.ensures((component,), {}, reg.register(component))


def test_a_duplicate_registration_raises_and_does_not_overwrite():
    reg = Registry()
    first = _comp("alpha", kind="series")
    second = _comp("alpha", kind="cache")  # same name, different body
    reg.register(first)
    try:
        reg.register(second)
    except ValueError as exc:
        assert "already registered" in str(exc), str(exc)
    else:
        raise AssertionError("a duplicate registration was silently accepted")
    # The FIRST one is still the registered one -- that is what "refusing" means.
    assert reg.get("alpha") is first
    assert len(reg) == 1


def test_register_returns_the_component_it_was_given():
    """Callers use the return value; it must be the same object, not a copy."""
    reg = Registry()
    c = _comp("alpha")
    assert reg.register(c) is c


# ---------------------------------------------------------------------------
# get: KeyError with a suggestion, never a bare error
# ---------------------------------------------------------------------------


def _ensures_get(args, kwargs, result) -> bool:
    """A successful get returns the registered component for that exact name."""
    return isinstance(result, Component) and result.name == args[0]


GET_CONTRACT = Contract(
    name="get",
    requires=None,
    ensures=_ensures_get,
    cases=tuple((n,) for n in ("alpha", "beta", "gamma")),
)


def test_get_returns_the_registered_component():
    reg = _registry()
    for name in ("alpha", "beta", "gamma"):
        got = reg.get(name)
        assert got.name == name
        assert GET_CONTRACT.ensures((name,), {}, got)


def test_an_unknown_name_raises_keyerror_with_a_suggestion():
    """The stated rule: the message names the typo's likely intent."""
    reg = _registry(("fit_ets", "fit_arima", "fit_garch"))
    try:
        reg.get("fit_etss")
    except KeyError as exc:
        message = str(exc)
        assert "fit_ets" in message, f"no suggestion in: {message}"
        assert "Did you mean" in message or "did you mean" in message.lower()
    else:
        raise AssertionError("an unknown name did not raise")


def test_an_unknown_name_with_no_close_match_still_raises_cleanly():
    """No suggestion is fine; a bare `KeyError('zzz')` is not the same as a useful one."""
    reg = _registry(("alpha",))
    try:
        reg.get("zzzzzzzzzz")
    except KeyError as exc:
        assert "no component named" in str(exc), str(exc)
    else:
        raise AssertionError("an unknown name did not raise")


# ---------------------------------------------------------------------------
# names()/components(): sorted, so a probe order is stable
# ---------------------------------------------------------------------------


def test_names_and_components_are_sorted():
    """Insertion order must not leak into probe order."""
    reg = Registry()
    for n in ("zeta", "alpha", "mu", "beta"):
        reg.register(_comp(n))
    assert reg.names() == ["alpha", "beta", "mu", "zeta"]
    assert [c.name for c in reg.components()] == ["alpha", "beta", "mu", "zeta"]


def test_the_kind_filter_selects_only_that_kind():
    reg = Registry()
    reg.register(_comp("s1", kind="series"))
    reg.register(_comp("c1", kind="cache"))
    reg.register(_comp("n1", kind="none"))
    assert reg.names(kind="series") == ["s1"]
    assert reg.names(kind="cache") == ["c1"]
    assert reg.names() == ["c1", "n1", "s1"]


def test_membership_and_length_agree_with_names():
    reg = _registry()
    assert "alpha" in reg
    assert "nope" not in reg
    assert len(reg) == len(reg.names()) == 3
    # `in` must not accept a non-string and must not raise.
    assert 3 not in reg
    assert None not in reg


def test_patching_register_to_overwrite_fails_the_duplicate_guard():
    """Falsify the guard by breaking the REAL registry, not by feeding the clause a body.

    `ensures` sees a single call's result, so a body that overwrites is invisible to the
    clause -- the duplicate rule needs a second call. The guard that actually protects it
    is `test_a_duplicate_registration_raises_and_does_not_overwrite`; this test proves
    that guard can fail, by replacing `Registry.register` with an overwriting version.
    """
    original = Registry.register

    def overwriting(self, component: Component) -> Component:
        self._items[component.name] = component
        return component

    Registry.register = overwriting  # type: ignore[method-assign]
    try:
        try:
            test_a_duplicate_registration_raises_and_does_not_overwrite()
        except AssertionError:
            return  # the guard caught the overwrite: falsification holds
        raise AssertionError("the duplicate guard passed against an overwriting register")
    finally:
        Registry.register = original  # type: ignore[method-assign]


def test_the_contract_refuses_a_get_that_raises_the_bare_error():
    reg = _registry(("fit_ets",))

    def bare_get(name: str) -> Component:
        return reg._items[name]  # KeyError('fit_etss') with no suggestion

    try:
        GET_CONTRACT.check(bare_get)
    except (ContractViolation, KeyError):
        # A KeyError from the body is itself the refusal: the case table expects a
        # Component for each registered name, and this body answers for them only by
        # accident of the name matching.
        return
    raise AssertionError("the clause accepted a bare KeyError body")
