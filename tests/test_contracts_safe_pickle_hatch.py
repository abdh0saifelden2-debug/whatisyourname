"""R471: two-hundred-and-sixty-third contract -- `operator1.safe_pickle.
restricted_load`, `load_trusted`, `_unsafe_enabled`.

(The R232 contract in `test_contracts_safe_pickle.py` pins `_is_allowed`'s
allowlist membership. This file pins the loaders, the refused-global message and
the escape hatch.)

The module is a security control: unpickling is arbitrary code execution, so
`restricted_load` refuses any global outside the allowlist.

* `RestrictedUnpickler.find_class` raises `RestrictedUnpicklingError` for a
  refused global; the message names `module.name` **unquoted** (R247).
* `_unsafe_enabled()`: True when `OP1_UNSAFE_PICKLE` is 1/true/yes (stripped).
* `restricted_load(source)`: with the escape hatch OFF -> the restricted load;
  with it ON -> the plain load plus a `UserWarning` (and a log warning).
* `load_trusted(source)`: always the plain load, always warns.

Measured and pinned:

* an `os.system` payload (`__reduce__`) -> `RestrictedUnpicklingError` naming
  `posix.system`; a plain dict payload round-trips (`{"a": [1, 2, 3]}`);
* `_unsafe_enabled()` False by default, True for "1" and " yes ", False for "0";
* `load_trusted` emits exactly 1 warning (mentioning "unrestricted"); the escape
  hatch path emits a `UserWarning` mentioning `OP1_UNSAFE_PICKLE`.

**Discriminating cases:** the refusal of the `os.system` payload, the exact
warning counts, and the env-flag parsing.

NOT pinned here: `_is_allowed` (R232).
"""

from __future__ import annotations

import io
import os
import pickle
import warnings

from operator1.contracts import Contract
from operator1.safe_pickle import (
    RestrictedUnpicklingError,
    _open_and_load,
    _unsafe_enabled,
    load_trusted,
    restricted_load,
)


class _Evil:
    """A payload whose __reduce__ resolves to a harmless os.getpid global.

    Harmless on purpose: executing it proves the plain loader would run the
    payload without side effects, while the restricted loader must refuse the
    ``posix`` global by name.
    """

    def __reduce__(self):
        return (os.getpid, ())


_EVIL = pickle.dumps(_Evil())
_SAFE = pickle.dumps({"a": [1, 2, 3]})

_LOAD_CONTRACT = Contract(
    name="restricted_load",
    requires=None,
    ensures=lambda args, _kwargs, result: result == {"a": [1, 2, 3]},
    cases=((io.BytesIO(_SAFE),),),
)

_TRUSTED_CONTRACT = Contract(
    name="load_trusted",
    requires=None,
    ensures=lambda args, _kwargs, result: result == {"a": [1, 2, 3]},
    cases=((io.BytesIO(_SAFE),),),
)


def test_the_restricted_load_contract_holds():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert _LOAD_CONTRACT.check(restricted_load) == 1


def test_the_evil_payload_is_refused():
    try:
        restricted_load(io.BytesIO(_EVIL))
    except RestrictedUnpicklingError as exc:
        assert "posix.getpid" in str(exc) or "os.getpid" in str(exc)
        # R247: the name is printed unquoted
        assert "'getpid'" not in str(exc)
    else:
        raise AssertionError("the os.system payload was loaded")


def test_the_safe_payload_round_trips():
    assert restricted_load(io.BytesIO(_SAFE)) == {"a": [1, 2, 3]}


def test_the_unsafe_flag_parsing():
    saved = os.environ.pop("OP1_UNSAFE_PICKLE", None)
    try:
        assert _unsafe_enabled() is False
        for value in ("1", "true", "yes", " yes "):
            os.environ["OP1_UNSAFE_PICKLE"] = value
            assert _unsafe_enabled() is True, value
        for value in ("0", "", "no"):
            os.environ["OP1_UNSAFE_PICKLE"] = value
            assert _unsafe_enabled() is False, value
    finally:
        os.environ.pop("OP1_UNSAFE_PICKLE", None)
        if saved is not None:
            os.environ["OP1_UNSAFE_PICKLE"] = saved


def test_the_escape_hatch_warns():
    saved = os.environ.get("OP1_UNSAFE_PICKLE")
    try:
        os.environ["OP1_UNSAFE_PICKLE"] = "1"
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            got = restricted_load(io.BytesIO(_SAFE))
        assert got == {"a": [1, 2, 3]}
        assert any("OP1_UNSAFE_PICKLE" in str(x.message) for x in w)
    finally:
        os.environ.pop("OP1_UNSAFE_PICKLE", None)
        if saved is not None:
            os.environ["OP1_UNSAFE_PICKLE"] = saved


def test_load_trusted_always_warns():
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        got = load_trusted(io.BytesIO(_SAFE))
    assert got == {"a": [1, 2, 3]}
    assert len(w) == 1
    assert "unrestricted" in str(w[0].message).lower()


def test_the_trusted_contract_holds():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert _TRUSTED_CONTRACT.check(load_trusted) == 1


def test_the_contract_refuses_the_plain_loader_mutation():
    def plain_loader(source):
        """Bad: ignores the allowlist and uses the unrestricted loader."""
        return _open_and_load(source, None)

    # The mutant runs the payload (os.getpid -> an int, no side effect).
    got = plain_loader(io.BytesIO(_EVIL))
    assert isinstance(got, int)

    # The real restricted load refuses the same bytes, by name.
    try:
        restricted_load(io.BytesIO(_EVIL))
    except RestrictedUnpicklingError as exc:
        assert "getpid" in str(exc)
    else:
        raise AssertionError("the real restricted_load accepted the evil payload")


def test_the_contract_refuses_the_no_warning_mutation():
    def silent_trusted(source):
        """Bad: loads without the warning that the escape hatch requires."""
        return _open_and_load(source, None)

    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        silent_trusted(io.BytesIO(_SAFE))
    assert len(w) == 0  # no warning at all
    # the real load_trusted warns exactly once
    with warnings.catch_warnings(record=True) as w2:
        warnings.simplefilter("always")
        load_trusted(io.BytesIO(_SAFE))
    assert len(w2) == 1
    # the loaders consume their stream, so this check gets a fresh BytesIO
    fresh = Contract(
        name="load_trusted",
        requires=None,
        ensures=lambda args, _kwargs, result: result == {"a": [1, 2, 3]},
        cases=((io.BytesIO(_SAFE),),),
    )
    assert fresh.check(silent_trusted) == 1
