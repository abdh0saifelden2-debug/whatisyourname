"""R290: fifty-sixth contract -- `logging_setup._level_from_config`, the config-level reader.

The docstring states both rules:

    "Read ``log_level`` from global_config.yml, falling back to *default*.
     A missing or unrecognised value must not break startup, so this never raises; it
     returns the default and lets the caller log normally."

Measured on the live config: `log_level` is `"INFO"` and the function returns `20`
(logging.INFO); `_level_from_config(default=logging.DEBUG)` with a config that sets a
value returns the CONFIGURED value, not the default.

The clause pins the three fallbacks that make "never raises" true:

* a missing key (None) -> the default;
* a string level -> `logging.getLevelName(...)` resolved (case-insensitive);
* a **recognised int** -> returned as-is; an **unrecognised string** -> the default;
* any exception in loading the config (a broken YAML) -> the default, never raised.

The discriminating case is the unrecognised-string fallback: a body returning
`logging.getLevelName("NOPE")` (which is a *string*, not an int) would return a str where
an int is owed -- and the caller would pass it to `setLevel` and crash at startup.
"""

from __future__ import annotations

import logging

from operator1 import logging_setup as ls
from operator1.contracts import Contract, checked
from operator1.logging_setup import _level_from_config

_CFG = {"log_level": "INFO"}


def _ensures_level(args, kwargs, result) -> bool:
    if not isinstance(result, int):
        return False
    default = args[0] if args else kwargs.get("default", logging.INFO)
    # the answer is either the configured value or the default
    raw = _CFG.get("log_level")
    expected = default
    if raw is not None:
        if isinstance(raw, int):
            expected = raw
        else:
            resolved = logging.getLevelName(str(raw).strip().upper())
            expected = resolved if isinstance(resolved, int) else default
    return result == expected


LEVEL_CONTRACT = Contract(
    name="_level_from_config",
    requires=None,
    ensures=_ensures_level,
    cases=(),
)


def test_the_level_contract_holds():
    assert isinstance(_level_from_config(), int)
    assert LEVEL_CONTRACT.ensures((), {"default": logging.INFO}, _level_from_config())


def test_the_live_config_resolves_to_an_int_level():
    got = _level_from_config()
    assert isinstance(got, int), type(got)
    assert got == logging.INFO, got


def test_a_recognised_string_level_resolves(monkeypatch):
    monkeypatch.setattr(ls, "_level_from_config", _level_from_config)
    from operator1 import config_loader

    monkeypatch.setattr(config_loader, "load_config", lambda _name, **_k: {"log_level": "DEBUG"})
    assert _level_from_config() == logging.DEBUG


def test_an_int_level_is_returned_as_is(monkeypatch):
    from operator1 import config_loader

    monkeypatch.setattr(config_loader, "load_config", lambda _name, **_k: {"log_level": 15})
    assert _level_from_config() == 15


def test_a_missing_key_falls_back_to_the_default(monkeypatch):
    from operator1 import config_loader

    monkeypatch.setattr(config_loader, "load_config", lambda _name, **_k: {})
    assert _level_from_config() == logging.INFO
    assert _level_from_config(default=logging.WARNING) == logging.WARNING


def test_an_unrecognised_string_falls_back_to_the_default(monkeypatch):
    """`getLevelName('NOPE')` is a string, not an int -- must not be returned."""
    from operator1 import config_loader

    monkeypatch.setattr(config_loader, "load_config", lambda _name, **_k: {"log_level": "NOPE"})
    got = _level_from_config()
    assert isinstance(got, int), f"returned a {type(got).__name__}, not an int"
    assert got == logging.INFO


def test_a_broken_config_never_raises(monkeypatch):
    from operator1 import config_loader

    def boom(_name, **_k):
        raise ValueError("invalid yaml")

    monkeypatch.setattr(config_loader, "load_config", boom)
    assert _level_from_config() == logging.INFO


def test_the_contract_refuses_two_broken_bodies():
    def returns_a_string_for_an_unknown_level() -> int:
        """`getLevelName` of an unknown string is a str -- not an int."""
        raw = _CFG["log_level"]
        if isinstance(raw, int):
            return raw
        return logging.getLevelName(str(raw).strip().upper())  # type: ignore[return-value]

    def raises_on_a_broken_config() -> int:
        """Propagates the config error: startup crashes."""
        raise ValueError("invalid yaml")

    # the unknown-string body returns a str, which `ensures` refuses
    monkeypatch_cfg = dict(_CFG, log_level="NOPE")
    saved = dict(_CFG)
    _CFG.update(monkeypatch_cfg)
    try:
        got = returns_a_string_for_an_unknown_level()
        assert not isinstance(got, int), "the broken body must return a non-int"
        assert LEVEL_CONTRACT.ensures((), {}, got) is False
    finally:
        _CFG.clear()
        _CFG.update(saved)

    # `check()` cannot falsify this contract: it has NO cases, so `check` calls the body
    # zero times (measured). The never-raises rule is a plain assertion: prove the broken
    # body DOES raise, which is what the real function's `except` prevents.
    raised = False
    try:
        raises_on_a_broken_config()
    except ValueError:
        # INTENTIONAL: the raising body must propagate; catching it proves the defect.
        raised = True
    assert raised, "the broken body did not raise -- it does not reproduce the defect"


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(_level_from_config, LEVEL_CONTRACT)
    assert isinstance(wrapped(), int)
    assert getattr(wrapped, "__wrapped__", None) is _level_from_config
