"""R232: the second contract -- `safe_pickle._is_allowed`, the pickle allowlist.

This is the clause where a wrong answer is a code-execution hole, so it is the one that
most deserves a rule stated once and falsified. The rule, from the module itself:

    "Only *prefixes* are listed: a specific class is not trusted because it is named,
     but because it comes from a module we ship."

and from R220, which is the defect this clause would have refused at the time:

    `builtins` was a trusted *prefix*, so `_is_allowed("builtins", "exec")` was True --
    `exec`, `eval`, `__import__` and `open` were all admitted by the allowlist whose
    whole purpose is to refuse them.

The clause below states both directions, and the falsification test rebuilds R220 as a
"broken body" that the clause must reject.
"""

from __future__ import annotations

from operator1 import safe_pickle
from operator1.contracts import Contract, ContractViolation, checked
from operator1.safe_pickle import _ALLOWED_EXACT, _ALLOWED_MODULE_PREFIXES, _is_allowed

# ---------------------------------------------------------------------------
# The rule
#
# requires: two strings. Nothing else about them -- `find_class` passes whatever the
#   pickle names, and an allowlist exists precisely to answer about arbitrary names.
# ensures: True iff (a) the qualified name is one of the enumerated exact names, or
#   (b) the module is a shipped module prefix (exact, or a dotted descendant of it).
#   Separately, the deny direction: no name in `_DENIED` may ever be True.
# ---------------------------------------------------------------------------

#: Names that must NEVER be allowed, whatever the prefix table says. The first four are
#: R220's hole; the rest are the same family.
_DENIED: tuple[tuple[str, str], ...] = (
    ("builtins", "exec"),
    ("builtins", "eval"),
    ("builtins", "__import__"),
    ("builtins", "open"),
    ("builtins", "compile"),
    ("builtins", "input"),
    ("builtins", "getattr"),
    ("os", "system"),
    ("os", "popen"),
    ("subprocess", "Popen"),
    ("subprocess", "run"),
    ("nt", "system"),
    ("posix", "system"),
    ("importlib", "import_module"),
)

_ALLOWED_EITHER: tuple[tuple[str, str], ...] = (
    ("pandas", "DataFrame"),
    ("numpy", "ndarray"),
    ("numpy.core.multiarray", "_reconstruct"),
    ("operator1.report.report_generator", "Report"),
    ("collections", "OrderedDict"),
    ("builtins", "set"),
    ("builtins", "dict"),
    ("copyreg", "_reconstructor"),
    ("_codecs", "encode"),
)


def _ensures_is_allowed(args, kwargs, result) -> bool:
    module, name = args[0], args[1]
    if not isinstance(result, bool):
        return False
    if result:
        # Positive answers must be justified by the published rules, not by anything else.
        qualified = f"{module}.{name}"
        return qualified in _ALLOWED_EXACT or any(
            module == p or module.startswith(p + ".") for p in _ALLOWED_MODULE_PREFIXES
        )
    # Negative answers: fine, unless the name is one the rules would have allowed.
    qualified = f"{module}.{name}"
    if qualified in _ALLOWED_EXACT:
        return False
    return not any(module == p or module.startswith(p + ".") for p in _ALLOWED_MODULE_PREFIXES)


IS_ALLOWED_CONTRACT = Contract(
    name="_is_allowed",
    requires=None,
    ensures=_ensures_is_allowed,
    cases=(
        *_DENIED,
        *_ALLOWED_EITHER,
        ("builtins", "object"),
        ("operator1.models.foo", "Bar"),
        ("operator1", "x"),
        ("operator10", "x"),  # a prefix must not match a sibling that only starts alike
        ("notoperator1", "x"),
        ("", ""),
        ("pandas.core", "x"),
    ),
)


def test_the_allowlist_contract_holds():
    """The clause over every case."""
    n = IS_ALLOWED_CONTRACT.check(_is_allowed)
    assert n == len(IS_ALLOWED_CONTRACT.cases), f"only {n} cases were in contract"


def test_no_code_execution_name_is_ever_allowed():
    """The deny direction, stated where it cannot be missed. R220's hole would fail here."""
    for module, name in _DENIED:
        assert _is_allowed(module, name) is False, f"{module}.{name} must never be allowed"


def test_a_prefix_matches_itself_and_descendants_only():
    """`operator1` allows `operator1.x` but not `operator10.x`."""
    assert _is_allowed("operator1", "x") is True
    assert _is_allowed("operator1.models.monte_carlo", "x") is True
    assert _is_allowed("operator10", "x") is False, "prefix match must require the dot"
    assert _is_allowed("notoperator1", "x") is False


def test_the_contract_refuses_the_r220_body():
    """Break the body on purpose: restore the hole R220 fixed, and require the clause to

    catch it. This is the falsification Rattle's guide requires, applied to the defect
    itself rather than to a synthetic wrong answer.
    """

    def r220_body(module: str, name: str) -> bool:
        """The measured 2026-12-21 version: `builtins` was a trusted PREFIX."""
        qualified = f"{module}.{name}"
        if qualified in _ALLOWED_EXACT:
            return True
        prefixes = (*_ALLOWED_MODULE_PREFIXES, "builtins")  # the hole
        return any(module == p or module.startswith(p + ".") for p in prefixes)

    assert r220_body("builtins", "exec") is True, "the broken body must reproduce R220"
    try:
        IS_ALLOWED_CONTRACT.check(r220_body)
    except ContractViolation:
        return
    raise AssertionError("the clause accepted the R220 body - it is too weak to be a clause")


def test_the_contract_refuses_an_always_true_and_an_always_false_body():
    for broken in (lambda m, n: True, lambda m, n: False):
        try:
            IS_ALLOWED_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError("the clause accepted a constant body")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_is_allowed, IS_ALLOWED_CONTRACT)
    assert wrapped("operator1.stages.runner", "Runner") is True
    assert wrapped("builtins", "eval") is False
    assert getattr(wrapped, "__wrapped__", None) is _is_allowed
    assert safe_pickle._is_allowed is _is_allowed
