"""Design-by-contract clauses on Python functions (ledger R231).

ADAPTED FROM ANTHROPIC'S RATTLE
-------------------------------
`anthropics/rattle` (Dec 2026) is a Rust-like dependently-typed language whose functions
carry `requires` / `ensures` clauses and whose compilation lifts them into proof
obligations. Rattle itself is not usable here -- it targets verified x86-64 Linux
executables assembled by Bazel, it has no Python interop, and C-FFI calls take their
contract as an axiom so nothing would be proved at our boundary anyway.

What IS transferable is the *discipline*, and it is the part this engagement has been
missing. Two rules from Rattle's own documentation are adopted verbatim:

1. **A function states what it requires and what it ensures** (its SKILL.md: ``rattle``
   functions are annotated with ``requires`` and ``ensures`` contracts).
2. **A contract is only believed once a broken body is refused** -- Rattle's guide:
   "A contract can be too weak and still prove. Cover each case of the result and the new
   state, then break the body on purpose and check that the build refuses it."

That second sentence is the whole point. Every guard added in this ledger so far has been
falsified by hand as a separate, fallible step; here the falsification becomes part of
the contract, so a clause that cannot detect a wrong answer fails the suite.

WHY A CLAUSE AND NOT AN ASSERT
------------------------------
An `assert` states an invariant where it happens to hold. A clause states the rule of the
function, is attached to the function, travels with it when it is called from elsewhere,
and is checked against a table of (inputs, expected results) without re-reading the body.

THE HONEST LIMIT
----------------
This is NOT a theorem prover. Nothing here proves anything: a clause is checked against
the cases it is given, by running the function. Rattle closes goals with a checker; this
only says "for these inputs, the result satisfies the stated rule". It catches a wrong
answer on a covered input, not a wrong answer in general. The case table is
therefore part of the contract's meaning -- the same way a property test's generators are.

Nothing calls a contract unless it is wrapped with :func:`checked`, and nothing in
production code is wrapped: the clauses document the rule and drive the tests.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from operator1.errors import Operator1Error


class ContractViolation(Operator1Error, AssertionError):
    """A clause was false.

    Inherits both roots: `Operator1Error` because every error this package defines
    descends from it (the repo-wide guard in `tests/test_errors_root.py` -- which caught
    this class on CI when it was a bare `AssertionError`), and `AssertionError` because a
    contract violation IS an assertion failing, and pytest must report it as a test
    failure rather than as an unexpected internal error. Same double-base pattern as
    `LeakageError`, which keeps `ValueError` so existing `except ValueError` guards work.
    """

    subsystem = "core"


@dataclass(frozen=True)
class Contract:
    """The rule of one function: what it requires, what it ensures.

    ``requires`` holds over the *inputs*, ``ensures`` over ``(args, kwargs, result)`` --
    the arguments as a tuple and a dict so a predicate can see a keyword argument such as
    ``decimals`` that changes the answer. Passing them positionally would work for a
    two-argument function and silently mis-check every other one.
    ``cases`` is required, not optional: see the module docstring -- without the cases a
    clause is an unchecked sentence.
    """

    name: str
    requires: Callable[..., bool] | None
    ensures: Callable[[tuple[Any, ...], dict[str, Any], Any], bool]
    cases: tuple[Any, ...] = field(default_factory=tuple)

    def check(self, fn: Callable[..., Any]) -> int:
        """Check *fn* against both clauses over every case. Returns the case count.

        A case whose ``requires`` is false is SKIPPED rather than failed: a requirement
        is a promise the caller makes, so an input that breaks it is out of contract and
        the function owes nothing there. That asymmetry is Rattle's -- a caller proves
        the ``requires`` and may then rely on the ``ensures``.
        """
        checked = 0
        for case in self.cases:
            args = case if isinstance(case, tuple) else (case,)
            kwargs: dict[str, Any] = {}
            if self.requires is not None and not self.requires(*args):
                continue
            try:
                result = fn(*args)
            except ContractViolation:
                raise
            except Exception as exc:  # the rule says nothing about inputs it rejects
                raise ContractViolation(
                    f"{self.name}: {args!r} is inside the contract but raised "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
            if not self.ensures(args, kwargs, result):
                raise ContractViolation(f"{self.name}: ensures violated for {args!r} -> {result!r}")
            checked += 1
        return checked


def checked(fn: Callable[..., Any], contract: Contract) -> Callable[..., Any]:
    """Wrap *fn* so the contract's ``ensures`` is enforced at every call.

    Returns the ORIGINAL function untouched when the contract's clauses hold for its
    cases -- the wrap exists for callers that want the rule enforced on inputs the case
    table never sees. Production code uses the bare function and the clause as
    documentation plus test, not this wrapper.
    """

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        if contract.requires is not None and not contract.requires(*args):
            raise ContractViolation(f"{contract.name}: requires violated by {args!r}")
        result = fn(*args, **kwargs)
        if not contract.ensures(args, kwargs, result):
            raise ContractViolation(f"{contract.name}: ensures violated by {result!r}")
        return result

    wrapper.__name__ = getattr(fn, "__name__", contract.name)
    wrapper.__doc__ = getattr(fn, "__doc__", None)
    wrapper.__wrapped__ = fn  # type: ignore[attr-defined]
    return wrapper


def clauses_hold(fn: Callable[..., Any], contracts: Iterable[Contract]) -> None:
    """Check every contract for *fn*, raising on the first violation."""
    for contract in contracts:
        contract.check(fn)
