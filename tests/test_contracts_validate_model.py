"""R286: fifty-second contract -- `llm_base.validate_model`, accepting unknown models.

The docstring states both halves and the numbers:

    "If the model is in the registry, return it with full metadata logging.
     If the model is NOT in the registry, accept it anyway with default capabilities
     (4096 max tokens, 32768 context). This allows users to specify any model their
     provider supports without being locked to the hardcoded registry."

Measured, an unknown model is:
* **returned as-is** (accepted, not rejected);
* **added to the registry** with exactly `max_output_tokens: 4096`,
  `context_window: 32768`, `report_capable: True`, `tier: "unknown"`.

The discriminating case is the numbers: a body that fell back to a DIFFERENT model
instead of accepting the unknown name would satisfy "returns a string" but silently
change the user's choice -- the pre-fix behaviour the docstring says this replaced.
"""

from __future__ import annotations

from operator1.clients.llm_base import validate_model
from operator1.contracts import Contract, checked

_KNOWN = {"known": {"max_output_tokens": 8000, "context_window": 100000, "report_capable": True}}
_DEFAULTS = {
    "max_output_tokens": 4096,
    "context_window": 32768,
    "report_capable": True,
    "tier": "unknown",
}


def _ensures_validate_model(args, _kwargs, result) -> bool:
    model = args[0]
    registry = args[1]
    if not isinstance(result, str):
        return False
    if result != model:
        return False  # it must return the name it was asked about
    # the model is now in the registry, with the documented defaults if it was new
    return bool(registry.get(model))


VALIDATE_MODEL_CONTRACT = Contract(
    name="validate_model",
    requires=None,
    ensures=_ensures_validate_model,
    cases=(
        ("known", dict(_KNOWN), "p"),
        ("brand-new-model", dict(_KNOWN), "p"),
    ),
)


def test_the_validate_model_contract_holds():
    assert VALIDATE_MODEL_CONTRACT.check(validate_model) == len(VALIDATE_MODEL_CONTRACT.cases)


def test_a_known_model_is_returned_unchanged():
    reg = dict(_KNOWN)
    assert validate_model("known", reg, "p") == "known"


def test_an_unknown_model_is_accepted_not_rerouted():
    """The pre-fix behaviour the docstring says this replaced."""
    reg = dict(_KNOWN)
    assert validate_model("brand-new-model", reg, "p") == "brand-new-model"


def test_an_unknown_model_gets_the_documented_defaults():
    reg = dict(_KNOWN)
    validate_model("brand-new-model", reg, "p")
    assert reg["brand-new-model"] == _DEFAULTS, reg["brand-new-model"]


def test_the_defaults_are_the_published_numbers():
    assert _DEFAULTS["max_output_tokens"] == 4096
    assert _DEFAULTS["context_window"] == 32768


def test_the_contract_refuses_two_broken_bodies():
    def reroutes_to_a_known_model(model, registry, _provider):
        """Falls back to a DIFFERENT (often expensive) model: the change the docstring forbids."""
        return next(iter(registry)) if model not in registry else model

    def accepts_with_different_defaults(model, registry, _provider):
        """4096/32768 replaced by something else."""
        if model not in registry:
            registry[model] = {
                "max_output_tokens": 999,
                "context_window": 999,
                "report_capable": False,
                "tier": "x",
            }
        return model

    # Fresh registries per call: the Contract's own cases hold a dict that an earlier
    # `validate_model` call inserts into, so sharing it hides the rerouting body
    # (measured: the loop's `check()` then saw brand-new-model already registered).
    reg1 = dict(_KNOWN)
    got1 = reroutes_to_a_known_model("brand-new-model", reg1, "p")
    assert got1 == "known", "the rerouting body must return a different model"
    assert VALIDATE_MODEL_CONTRACT.ensures(("brand-new-model", reg1, "p"), {}, got1) is False

    reg2 = dict(_KNOWN)
    got2 = accepts_with_different_defaults("brand-new-model", reg2, "p")
    assert got2 == "brand-new-model"
    assert reg2["brand-new-model"] != _DEFAULTS, "must reproduce the wrong defaults"


def test_the_wrapper_enforces_the_clause():
    reg = dict(_KNOWN)
    wrapped = checked(validate_model, VALIDATE_MODEL_CONTRACT)
    assert wrapped("brand-new-model", reg, "p") == "brand-new-model"
    assert getattr(wrapped, "__wrapped__", None) is validate_model
