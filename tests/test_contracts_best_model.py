"""R285: fifty-first contract -- `llm_base.get_best_model`, the cost-priority ranking.

The docstring states the rule and why it exists:

    "Pick the best cost-effective report-capable model from a provider's registry.
     Prefers stable/balanced tiers over flagship (Opus is $15/$75 per MTok -- too
     expensive for free-tier keys). The \"fast\" tier (Haiku at $0.25/$1.25) is preferred
     over \"flagship\" (Opus) for cost efficiency."

Measured rules:

* only `report_capable` entries are candidates; if there are none, the first model in
  the registry is returned;
* the tier priority is `balanced < stable < fast < preview < flagship` (an unknown tier
  sorts last, after flagship);
* within a tier, higher `max_output_tokens` wins.

The discriminating case is the tier order: a body taking the first candidate or sorting
by tokens alone would pick Opus (flagship) -- the exact cost the docstring is avoiding.
"""

from __future__ import annotations

from operator1.clients.llm_base import get_best_model
from operator1.contracts import Contract, ContractViolation, checked

_TIER = {"balanced": 0, "stable": 1, "fast": 2, "preview": 3, "flagship": 4}

_REGISTRY = {
    "opus": {"report_capable": True, "tier": "flagship", "max_output_tokens": 8000},
    "sonnet": {"report_capable": True, "tier": "balanced", "max_output_tokens": 8000},
    "haiku": {"report_capable": True, "tier": "fast", "max_output_tokens": 4000},
    "embed": {"report_capable": False, "tier": "fast"},
}


def _ensures_best_model(args, _kwargs, result) -> bool:
    registry = args[1]
    if not isinstance(result, str) or result not in registry:
        return False
    candidates = [
        (name, info) for name, info in registry.items() if info.get("report_capable", False)
    ]
    if not candidates:
        # the fallback: the first key of the registry
        return result == next(iter(registry))
    # the answer must be a report_capable candidate, and the ranked best
    ranked = sorted(
        candidates,
        key=lambda x: (_TIER.get(x[1].get("tier", "stable"), 5), -x[1].get("max_output_tokens", 0)),
    )
    return result == ranked[0][0]


BEST_MODEL_CONTRACT = Contract(
    name="get_best_model",
    requires=None,
    ensures=_ensures_best_model,
    cases=(
        ("p", _REGISTRY),
        ("p", {"a": {}, "b": {}}),
        (
            "p",
            {"x": {"report_capable": True, "tier": "flagship", "max_output_tokens": 8000}},
        ),
    ),
)


def test_the_best_model_contract_holds():
    assert BEST_MODEL_CONTRACT.check(get_best_model) == len(BEST_MODEL_CONTRACT.cases)


def test_a_balanced_tier_beats_a_flagship():
    assert get_best_model("p", _REGISTRY) == "sonnet"


def test_the_tier_order_is_balanced_stable_fast_preview_flagship():
    for better, worse in (
        ("balanced", "stable"),
        ("stable", "fast"),
        ("fast", "preview"),
        ("preview", "flagship"),
    ):
        reg = {
            "better": {"report_capable": True, "tier": better, "max_output_tokens": 100},
            "worse": {"report_capable": True, "tier": worse, "max_output_tokens": 9999},
        }
        assert get_best_model("p", reg) == "better", (better, worse)


def test_within_a_tier_the_larger_output_wins():
    reg = {
        "small": {"report_capable": True, "tier": "balanced", "max_output_tokens": 4000},
        "large": {"report_capable": True, "tier": "balanced", "max_output_tokens": 12000},
    }
    assert get_best_model("p", reg) == "large"


def test_a_non_report_capable_model_is_never_chosen():
    reg = {
        "embed": {"report_capable": False, "tier": "balanced", "max_output_tokens": 99999},
        "chat": {"report_capable": True, "tier": "flagship", "max_output_tokens": 100},
    }
    assert get_best_model("p", reg) == "chat"


def test_with_no_report_capable_model_the_first_entry_is_returned():
    assert get_best_model("p", {"first": {}, "second": {}}) == "first"


def test_an_unknown_tier_sorts_last():
    reg = {
        "odd": {"report_capable": True, "tier": "mystery", "max_output_tokens": 9999},
        "opus": {"report_capable": True, "tier": "flagship", "max_output_tokens": 100},
    }
    assert get_best_model("p", reg) == "opus"


def test_the_contract_refuses_two_broken_bodies():
    def picks_the_first_candidate(_provider, registry):
        """No ranking: the registry's first report_capable model wins (could be Opus)."""
        for name, info in registry.items():
            if info.get("report_capable", False):
                return name
        return next(iter(registry))

    def sorts_by_tokens_only(_provider, registry):
        """Ignores the tier: the largest-output model wins regardless of cost."""
        cands = [(n, i) for n, i in registry.items() if i.get("report_capable", False)]
        if not cands:
            return next(iter(registry))
        cands.sort(key=lambda x: -x[1].get("max_output_tokens", 0))
        return cands[0][0]

    for broken in (picks_the_first_candidate, sorts_by_tokens_only):
        try:
            BEST_MODEL_CONTRACT.check(broken)
        except ContractViolation:
            # INTENTIONAL: the falsification loop requires the clause to REFUSE the
            # broken body; a caught ContractViolation is the pass condition.
            continue
        raise AssertionError(f"the clause accepted a broken body: {broken.__name__}")


def test_the_wrapper_enforces_the_clause():
    wrapped = checked(get_best_model, BEST_MODEL_CONTRACT)
    assert wrapped("p", _REGISTRY) == "sonnet"
    assert getattr(wrapped, "__wrapped__", None) is get_best_model
