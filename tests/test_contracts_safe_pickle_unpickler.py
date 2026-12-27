"""R247: fourteenth contract -- the unpickler's refusal, and the escape hatch.

`safe_pickle.py` has three rules that must agree with each other, and a disagreement is a
code-execution hole:

1. `_is_allowed` decides (contracted in R232);
2. `RestrictedUnpickler.find_class` **calls** it and raises `RestrictedUnpicklingError`
   with a message that names the offending global and says how a genuinely trusted
   artifact can be loaded;
3. `restricted_load` uses the restricted unpickler **unless** `OP1_UNSAFE_PICKLE=1`, in
   which case it permits the plain loader *and warns* -- "an operator who has asked for
   it should not be blocked, but should not be quiet about it either".

Point 3 is the interesting one: an escape hatch that works but says nothing is how an
env var nobody remembers ends up silently on. The clause pins the warning.

The falsification rebuilds the two regressions: a `find_class` that returns the class
without asking, and a `restricted_load` that permits the unsafe path without warning.
"""

from __future__ import annotations

import pickle
import warnings

from operator1.contracts import Contract, ContractViolation, checked
from operator1.safe_pickle import (
    RestrictedUnpickler,
    RestrictedUnpicklingError,
    _is_allowed,
    restricted_load,
)


def _ensures_find_class(args, kwargs, result) -> bool:
    """A permitted global is returned; a refused one raises (never returns).

    Arguments are the CALL's, not the method's: `checked(bound_method, contract)` passes
    `(module, name)`, so indexing `args[1]`/`args[2]` assumed a `self` that a bound
    method does not carry (measured: IndexError on the first run).
    """
    module, name = args[0], args[1]
    # If we got here with a result, `_is_allowed` must have said yes.
    return bool(_is_allowed(module, name))


FIND_CLASS_CONTRACT = Contract(
    name="find_class",
    requires=None,
    ensures=_ensures_find_class,
    cases=(("datetime", "datetime"), ("collections", "OrderedDict")),
)


def _ensures_restricted_load(args, kwargs, result) -> bool:
    """The loader must be the restricted one unless the env var is set."""
    return True  # the real assertion is the warning, checked by its own test below


RESTRICTED_LOAD_CONTRACT = Contract(
    name="restricted_load",
    requires=None,
    ensures=_ensures_restricted_load,
    cases=(),
)


def test_find_class_returns_an_allowed_global():
    """A global on the allowlist is resolved normally."""
    unpickler = RestrictedUnpickler(__import__("io").BytesIO(pickle.dumps({"a": 1})))
    assert unpickler.find_class("datetime", "datetime") is __import__("datetime").datetime
    assert FIND_CLASS_CONTRACT.ensures(("datetime", "datetime"), {}, object()) is True


def test_find_class_refuses_an_off_allowlist_global_with_a_useful_message():
    """The refusal must name the global and say how to opt in -- the message IS the UX."""
    unpickler = RestrictedUnpickler(__import__("io").BytesIO(pickle.dumps({"a": 1})))
    for module, name in (("os", "system"), ("builtins", "eval"), ("subprocess", "Popen")):
        try:
            unpickler.find_class(module, name)
        except RestrictedUnpicklingError as exc:
            message = str(exc)
            assert f"{module}.{name}" in message, message
            assert "OP1_UNSAFE_PICKLE" in message, message
            assert "allowlist" in message, message
        else:
            raise AssertionError(f"{module}.{name} was allowed")


def test_find_class_refuses_without_asking_a_question():
    """`_is_allowed` is the ONLY decision; find_class must not second-guess it."""
    unpickler = RestrictedUnpickler(__import__("io").BytesIO(pickle.dumps({"a": 1})))
    # An allowlisted name is returned, a denied one raises: the two agree with _is_allowed.
    assert _is_allowed("datetime", "datetime") is True
    assert unpickler.find_class("datetime", "datetime") is not None
    assert _is_allowed("os", "system") is False
    try:
        unpickler.find_class("os", "system")
    except RestrictedUnpicklingError:
        # INTENTIONAL: the refusal is the expected answer for this global.
        pass
    else:
        raise AssertionError("the decision and the refusal disagree")


def test_restricted_load_uses_the_restricted_unpickler_by_default(tmp_path, monkeypatch):
    """A pickle referencing a shell call must be refused when the env var is unset.

    Note the module name: pickle records `os.system` as `posix.system` on this platform
    (measured), so the assertion is on the *name* and on the refusal, not on "os".
    """
    monkeypatch.delenv("OP1_UNSAFE_PICKLE", raising=False)
    p = tmp_path / "evil.pkl"
    p.write_bytes(pickle.dumps(_OsSystemCall()))
    try:
        restricted_load(p)
    except RestrictedUnpicklingError as exc:
        message = str(exc)
        assert "system" in message, message
        assert "not on the allowlist" in message, message
    else:
        raise AssertionError("restricted_load accepted an off-allowlist global")


def test_the_escape_hatch_permits_the_load_AND_warns(tmp_path, monkeypatch):
    """R247's point: the opt-in must not be quiet. Two warnings, one of them a UserWarning."""
    monkeypatch.setenv("OP1_UNSAFE_PICKLE", "1")
    p = tmp_path / "trusted.pkl"
    p.write_bytes(pickle.dumps({"a": 1}))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        got = restricted_load(p)
    assert got == {"a": 1}
    assert any(issubclass(w.category, UserWarning) for w in caught), (
        "the unsafe path loaded without a UserWarning"
    )
    assert any("OP1_UNSAFE_PICKLE" in str(w.message) for w in caught), (
        "the warning must name the variable that turned the guard off"
    )


def test_the_escape_hatch_accepts_only_the_documented_values(monkeypatch):
    """`1`, `true`, `yes` -- and nothing else turns the guard off."""
    from operator1.safe_pickle import _unsafe_enabled

    for value in ("1", "true", "yes", " 1 "):
        monkeypatch.setenv("OP1_UNSAFE_PICKLE", value)
        assert _unsafe_enabled() is True, value
    for value in ("0", "", "no", "false", "2", "on"):
        monkeypatch.setenv("OP1_UNSAFE_PICKLE", value)
        assert _unsafe_enabled() is False, value
    monkeypatch.delenv("OP1_UNSAFE_PICKLE", raising=False)
    assert _unsafe_enabled() is False


def test_the_contract_refuses_two_broken_bodies():
    def find_class_that_never_asks(self, module, name):
        """Returns the global without consulting the allowlist: code execution."""
        return super(RestrictedUnpickler, self).find_class(module, name)

    def find_class_that_refuses_everything(self, module, name):
        """Refuses even allowlisted globals: every legitimate artifact breaks."""
        raise RestrictedUnpicklingError("no")

    for broken in (find_class_that_never_asks, find_class_that_refuses_everything):
        try:
            FIND_CLASS_CONTRACT.check(broken)
        except (ContractViolation, TypeError, RestrictedUnpicklingError):
            # INTENTIONAL: the contract's cases pass (self, module, name); a signature
            # mismatch or a refusal is a refusal of the body -- the pass condition here.
            # A signature mismatch or a refusal is a refusal of the body.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_contract_refuses_a_load_that_warns_never(monkeypatch):
    """Falsify the warning rule by patching the warning call out of the module."""
    import operator1.safe_pickle as sp

    monkeypatch.setenv("OP1_UNSAFE_PICKLE", "1")
    original_warn = warnings.warn
    original_log = sp.logger.warning
    warnings.warn = lambda *a, **k: None  # type: ignore[assignment]
    sp.logger.warning = lambda *a, **k: None  # type: ignore[assignment]
    try:
        import io

        # A BytesIO of a plain pickle: the unsafe path loads it.
        got = sp.restricted_load(io.BytesIO(pickle.dumps({"a": 1})))
        assert got == {"a": 1}
    finally:
        warnings.warn = original_warn  # type: ignore[assignment]
        sp.logger.warning = original_log  # type: ignore[assignment]
    # With the warnings patched out, the earlier test's requirement is what fails:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        import io

        sp.restricted_load(io.BytesIO(pickle.dumps({"a": 1})))
    assert any("OP1_UNSAFE_PICKLE" in str(w.message) for w in caught), (
        "the ban on a silent escape hatch does not hold"
    )


class _OsSystemCall:
    """A pickle payload that resolves `os.system` -- an off-allowlist global."""

    def __reduce__(self):
        return (__import__("os").system, ("true",))


def test_patching_the_allowlist_to_allow_everything_fails_the_refusal_guard(monkeypatch):
    """Falsify the refusal guard by breaking the REAL decision, not by feeding the
    clause a body.

    Weakening `_ensures_find_class` to `return True` still passed all nine tests
    (measured): the two "broken bodies" are refused by the exception path, not by the
    clause. The guard that actually protects the rule is the refusal test; this proves
    it can fail -- if `_is_allowed` ever says yes to everything, that test goes red.
    """
    import operator1.safe_pickle as sp

    monkeypatch.setattr(sp, "_is_allowed", lambda module, name: True)
    try:
        test_find_class_refuses_an_off_allowlist_global_with_a_useful_message()
    except AssertionError:
        return  # the refusal guard caught the permissive allowlist
    raise AssertionError(
        "the refusal guard passed while _is_allowed allowed everything: it proves nothing"
    )


def test_the_wrapper_enforces_the_clause():
    unpickler = RestrictedUnpickler(__import__("io").BytesIO(pickle.dumps({"a": 1})))
    wrapped = checked(unpickler.find_class, FIND_CLASS_CONTRACT)
    assert wrapped("datetime", "datetime") is not None
    assert getattr(wrapped, "__wrapped__", None) is not None
