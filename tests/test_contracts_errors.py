"""R272: thirty-eighth contract -- `operator1.errors`, the error root and its subsystem map.

The module docstring states both rules:

    "Catching this catches the package's own failures and nothing else. It deliberately
     does **not** subclass any builtin error: MissingArtifactError keeps
     FileNotFoundError as its parent ... so it is re-parented onto *this* root **and**
     keeps its builtin base via explicit multiple inheritance at its definition site."

and the `subsystem` attribute:

    "Coarse grouping for monitors and for `except` clauses that want one subsystem.
     A class attribute, not a parsed message: string-matching for structure is the defect
     R13/R14 recorded."

Measured: Operator1Error -> Exception (no builtin base); StepError/ClientError/DataError/
ConfigError/LeakageRoot -> Operator1Error with subsystem step/client/data/config/leakage.
The clause pins: every root subclass descends from Operator1Error, each carries a
non-empty `subsystem` string, the subsystems are distinct, and the root itself is not a
subclass of a builtin error (the "catches its own failures and nothing else" rule).
"""

from __future__ import annotations

from operator1.contracts import Contract, checked
from operator1.errors import (
    ClientError,
    ConfigError,
    DataError,
    LeakageRoot,
    Operator1Error,
    StepError,
)

_SUBCLASSES = (StepError, ClientError, DataError, ConfigError, LeakageRoot)

#: The subsystem map the module publishes, measured.
_EXPECTED = {
    Operator1Error: "core",
    StepError: "step",
    ClientError: "client",
    DataError: "data",
    ConfigError: "config",
    LeakageRoot: "leakage",
}


def _ensures_error_class(args, _kwargs, result) -> bool:
    """Every class in the family descends from the root and has a subsystem string."""
    cls = args[0]
    if not isinstance(result, str) or not result:
        return False
    if not issubclass(cls, Operator1Error):
        return False
    return result == cls.subsystem


ERROR_CONTRACT = Contract(
    name="Operator1Error.subsystem",
    requires=None,
    ensures=_ensures_error_class,
    cases=tuple((c,) for c in _EXPECTED),
)


def test_the_error_contract_holds():
    for cls in _EXPECTED:
        assert ERROR_CONTRACT.ensures((cls,), {}, cls.subsystem), cls.__name__


def test_every_root_subclass_descends_from_the_root():
    for cls in _SUBCLASSES:
        assert issubclass(cls, Operator1Error), cls.__name__
        assert cls.__bases__ == (Operator1Error,), cls.__name__


def test_the_root_is_not_a_builtin_error_subclass():
    """ "catches the package's own failures and nothing else"."""
    assert Operator1Error.__bases__ == (Exception,), Operator1Error.__bases__
    # it must NOT be catchable as ValueError / OSError etc.
    for builtin in (ValueError, TypeError, KeyError, OSError):
        assert not issubclass(Operator1Error, builtin), builtin


def test_the_subsystem_strings_are_distinct_and_published():
    subsystems = {cls: cls.subsystem for cls in _EXPECTED}
    assert subsystems == _EXPECTED, subsystems
    values = list(_EXPECTED.values())
    assert len(values) == len(set(values)), f"duplicate subsystem strings: {values}"


def test_an_instance_carries_its_subsystem_and_message():
    err = DataError("bad row")
    assert err.subsystem == "data"
    assert str(err) == "bad row"
    assert isinstance(err, Operator1Error)


def test_the_contract_refuses_two_broken_bodies():
    class Orphan(Exception):
        """Not rooted at Operator1Error: caught by `except Exception` only."""

    class EmptySubsystem(Operator1Error):
        subsystem = ""

    assert ERROR_CONTRACT.ensures((Orphan,), {}, "core") is False
    assert ERROR_CONTRACT.ensures((EmptySubsystem,), {}, "") is False
    # ...and the two real classes would be accepted, so the refusal is about them
    assert ERROR_CONTRACT.ensures((DataError,), {}, "data") is True


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(lambda cls: cls.subsystem, ERROR_CONTRACT)
    assert wrapped(ClientError) == "client"
    assert getattr(wrapped, "__wrapped__", None) is not None
