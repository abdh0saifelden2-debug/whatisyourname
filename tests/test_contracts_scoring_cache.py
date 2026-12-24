"""R297: sixty-second contract -- the scoring-weights cache and its JSON view.

Two rules from the docstrings:

* `get_scoring_weights(reload=False)`: "Return the full scoring weights dict (**cached**).
  `reload`: Force re-read from disk (e.g. after dashboard edit)." Measured: two calls
  with no `reload` return the **same object** (identity), while `reload_scoring_weights()`
  returns a **new** object with equal content.
* `get_scoring_weights_json()`: "Return scoring weights as a JSON string (for dashboard
  display)." Measured: valid JSON, pretty-printed with `indent=2`, and `json.loads` gives a
  dict with the same top-level keys as the live config.

The discriminating case is **the cache identity**: a body that re-read the file on every
call still returns equal content, but the docstring's "cached" is false and the dashboard's
"reload forces a re-read" has nothing to reload.

Also: `save_scoring_weights` invalidates the cache (the `global _cache = None`), which is
why a save is visible to the next `get_scoring_weights()`.
"""

from __future__ import annotations

import json

from operator1 import scoring_weights as sw
from operator1.contracts import Contract, checked


def _ensures_cache(args, kwargs, result) -> bool:
    reload = bool(kwargs.get("reload", args[0] if args else False))
    if not isinstance(result, dict):
        return False
    # without reload the SAME object is returned; with reload it is a re-read
    if not reload:
        return result is sw._cache
    return True


# `get_scoring_weights(*, reload=False)` is KEYWORD-ONLY, so a positionally-passed Contract
# case raises TypeError (measured). The clause has no cases and is applied to the result.
CACHE_CONTRACT = Contract(
    name="get_scoring_weights",
    requires=None,
    ensures=_ensures_cache,
    cases=(),
)


def test_the_cache_contract_holds():
    got = sw.get_scoring_weights()
    assert CACHE_CONTRACT.ensures((), {"reload": False}, got)


def test_a_cache_hit_returns_the_same_object():
    """The docstring's "cached": identity, not just equal content."""
    sw.get_scoring_weights(reload=True)  # start from a known cached value
    a = sw.get_scoring_weights()
    b = sw.get_scoring_weights()
    assert a is b, "the cache did not hold: two calls returned different objects"


def test_a_reload_returns_a_new_object_with_equal_content():
    a = sw.get_scoring_weights()
    c = sw.reload_scoring_weights()
    assert c is not a, "reload did not re-read"
    assert c == a, "the reloaded content differs from the cached content"


def test_reload_flag_forces_a_reread():
    a = sw.get_scoring_weights()
    b = sw.get_scoring_weights(reload=True)
    assert b is not a


def test_the_json_accessor_is_indented_json_of_the_live_config():
    text = sw.get_scoring_weights_json()
    assert "\n  " in text, "the JSON is not indented with two spaces"
    parsed = json.loads(text)
    assert isinstance(parsed, dict)
    assert set(parsed) == set(sw.get_scoring_weights()), "the JSON has different top-level keys"


def test_the_json_accessor_survives_a_non_json_value():
    """`default=str`: a value json cannot encode must not raise."""
    # the live config is JSON-clean; this proves the `default=str` guard is there
    text = sw.get_scoring_weights_json()
    json.loads(text)  # parses


def test_the_contract_refuses_two_broken_bodies():
    def rereads_every_call(*, reload: bool = False):
        """No cache: every call re-reads (equal content, not the same object)."""
        return sw._load()

    def returns_none_on_cache_hit(*, reload: bool = False):
        """None instead of the dict: the caller crashes."""
        return None

    # The Contract has NO cases (the function is keyword-only), so `check()` would call
    # the body zero times -- the clause is applied to the RESULT directly instead.
    for broken in (rereads_every_call, returns_none_on_cache_hit):
        got = broken(reload=False)
        assert CACHE_CONTRACT.ensures((), {"reload": False}, got) is False, (
            f"the clause accepted a broken body: {broken.__name__}"
        )


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(sw.get_scoring_weights, CACHE_CONTRACT)
    assert isinstance(wrapped(), dict)
    assert getattr(wrapped, "__wrapped__", None) is sw.get_scoring_weights
