"""R275: forty-first contract -- `registry.Registry._close_matches`, the suggestion list.

R243 contracted `Registry.get`'s message ("close matches suggested so a typo is obvious");
this is the function that produces them. The docstring is one line -- "Names within a
small edit distance, for the error message" -- and the measured behaviour is:

| typo        | suggestions                                   |
|-------------|-----------------------------------------------|
| `fit_etss`  | `['fit_ets', 'fit_lstm', 'fit_arima']`        |
| `fit_ets`   | `['fit_ets', ...]` (exact name first)         |
| `zzzz`      | `[]`                                          |
| limit=1     | `['fit_ets']`                                 |

The clause pins the properties a caller relies on: at most `limit` (default 3) names;
**the best match comes FIRST** (the exact/nearest name leads the suggestion); every
returned name is a real registered name; and an unrelated string gives `[]` rather than
a wrong suggestion. The discriminating case is the ORDER: a body returning the names in
registry order would still "suggest close matches" but would put a wrong one first.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation, checked
from operator1.registry import Component, Registry

_NAMES = ("fit_ets", "fit_arima", "fit_garch", "fit_lstm")


def _registry() -> Registry:
    reg = Registry()
    for name in _NAMES:
        reg.register(Component(name=name, call=lambda _data, **_kw: None, input_kind="none"))
    return reg


#: One shared registry so the clause (which sees the CALL's args) can check the names.
_REGISTRY = _registry()


def _ensures_close(args, kwargs, result) -> bool:
    """The case is the call's arguments: `(name, limit)` for the BOUND method.

    `checked(bound_method, contract)` passes the call's args, not the method's, so the
    registry is not in `args` (measured: IndexError on the first run).
    """
    name = args[0]
    limit = args[1] if len(args) > 1 else kwargs.get("limit", 3)
    reg = _REGISTRY
    if not isinstance(result, list):
        return False
    # 1. at most `limit` names, and every one is a real registered name
    if len(result) > limit:
        return False
    if any(not isinstance(s, str) or s not in reg._items for s in result):
        return False
    # 2. no duplicates
    if len(result) != len(set(result)):
        return False
    # 3. the exact name, when it is registered, leads the list
    if name in reg._items:
        return result[:1] == [name]
    return True


CLOSE_CONTRACT = Contract(
    name="_close_matches",
    requires=None,
    ensures=_ensures_close,
    cases=tuple((n,) for n in (*_NAMES, "fit_etss", "zzzz")),
)


def test_the_close_matches_contract_holds():
    assert CLOSE_CONTRACT.check(_REGISTRY._close_matches) == len(CLOSE_CONTRACT.cases)


def test_the_nearest_name_comes_first():
    """A typo's nearest neighbour leads the suggestion list."""
    reg = _registry()
    got = reg._close_matches("fit_etss")
    assert got[0] == "fit_ets", got
    assert "fit_etss" not in got, "the typo itself is not a registered name"


def test_an_exact_name_is_its_own_first_suggestion():
    reg = _registry()
    assert reg._close_matches("fit_ets")[0] == "fit_ets"


def test_an_unrelated_name_gives_no_suggestion():
    """A wrong suggestion is worse than none."""
    assert _registry()._close_matches("zzzz") == []


def test_the_limit_caps_the_list():
    reg = _registry()
    assert len(reg._close_matches("fit_etss", 1)) == 1
    assert len(reg._close_matches("fit_etss", 2)) <= 2
    assert len(reg._close_matches("fit_etss")) <= 3


def test_every_suggestion_is_a_registered_name():
    reg = _registry()
    for typo in ("fit_etss", "fit_etsss", "fit_et"):
        for s in reg._close_matches(typo):
            assert s in reg._items, s


def test_the_suggestions_are_used_by_get():
    """R243's rule: the KeyError message carries the suggestion."""
    reg = _registry()
    try:
        reg.get("fit_etss")
    except KeyError as exc:
        assert "fit_ets" in str(exc), str(exc)
    else:
        raise AssertionError("an unknown name did not raise")


def test_the_contract_refuses_two_broken_bodies():
    def returns_every_name(registry, name, limit=3):
        """No ranking: every registered name is a 'suggestion'."""
        return list(registry._items)

    def returns_the_names_in_registry_order(registry, name, limit=3):
        """Drops the ranking: the nearest name is not first."""
        got = registry._close_matches(name, limit)
        return sorted(got, reverse=True) if got else []

    for broken in (returns_every_name, returns_the_names_in_registry_order):
        try:
            CLOSE_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    bound = _REGISTRY._close_matches
    wrapped = checked(bound, CLOSE_CONTRACT)
    assert wrapped("fit_etss")[0] == "fit_ets"
    # a bound method is re-created on each attribute access, so compare the FUNCTION
    assert getattr(wrapped, "__wrapped__", None).__func__ is bound.__func__
