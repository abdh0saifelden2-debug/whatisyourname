"""R333: ninety-eighth contract -- `signal_ic`: the signal-speed classifier, the IC
filter and the profile serialiser.

The module docstring states the purpose: "Computes rolling Spearman rank correlation
between every derived signal and forward returns at multiple horizons. Produces IC, ICIR
(IC Information Ratio), and per-signal decay curves. The IC matrix is the single most
important feedback mechanism in the pipeline: it tells us which signals actually predict
future returns and which are noise. Signals with |ICIR| < threshold are pruned from the
ensemble."

Measured and pinned:

* `classify_signal_speed` returns exactly `slow`, `medium` or `fast`; the **53-entry
  `_SIGNAL_SPEED` table wins first** (`current_ratio` slow, `inst_flow_momentum`
  medium, `return_1d` fast), then the **keyword heuristics** run in order: `ratio`,
  `margin`, `yield`, `score`, `z_`, `m_`, `runway` -> slow; `sue`, `pead`, `surprise`,
  `momentum`, `sentiment`, `inst_` -> medium; `return`, `vol`, `drawdown`, `adx`,
  `obv`, `macd`, `bb_`, `beta` -> fast; and **an unmatched name is `medium`** (the
  documented conservative default);
* **every real `*_score` column is in the table**, so the `score` -> slow heuristic does
  not shadow it (`sue_score` and `sentiment_score` are `medium` by table);
* `get_ic_weighted_signals`: **no filtering when IC was not computed** (`available` False
  or an empty `strong_signals`), otherwise keeps `strong_set | always_keep`, where the
  five always-keep names are `survival_probability`, `company_survival_mode_flag`,
  `fh_composite_score`, `stability_score_21d` and `online_change_score`;
* `to_profile_dict`: `{"available": False, "error": ...}` when unavailable, else the
  counts, the first **10** strong/weak names, the first **20** matrix rows rounded to 4
  places, and the speed map.

**The discriminating case is the always-keep set.** A body that filtered purely by
`strong_set` still returns a list of the right type and length, and would **prune the
survival columns** -- the five names that the docstring's "always-keep variables" says
survive regardless of IC. The clause pins them.

NOT pinned here: `compute_signal_ic`'s Spearman implementation (a statistical method
whose values are pinned by the model-quality ledger), and the ICIR threshold itself
(read from config).
"""

from __future__ import annotations

from operator1.analysis.signal_ic import (
    _SIGNAL_SPEED,
    SignalICResult,
    classify_signal_speed,
    get_ic_weighted_signals,
)
from operator1.contracts import Contract, ContractViolation

_ALWAYS_KEEP = {
    "survival_probability",
    "company_survival_mode_flag",
    "fh_composite_score",
    "stability_score_21d",
    "online_change_score",
}


def _result(available: bool, strong: list[str]) -> SignalICResult:
    return SignalICResult(available=available, strong_signals=list(strong))


def _ensures_speed(args, _kwargs, result) -> bool:
    name = args[0]
    if result not in {"slow", "medium", "fast"}:
        return False
    if name in _SIGNAL_SPEED:
        return result == _SIGNAL_SPEED[name]
    lower = name.lower()
    # the heuristic order is the rule: the first matching family wins
    if any(k in lower for k in ("ratio", "margin", "yield", "score", "z_", "m_", "runway")):
        return result == "slow"
    if any(k in lower for k in ("sue", "pead", "surprise", "momentum", "sentiment", "inst_")):
        return result == "medium"
    if any(k in lower for k in ("return", "vol", "drawdown", "adx", "obv", "macd", "bb_", "beta")):
        return result == "fast"
    return result == "medium"


def _ensures_filter(args, _kwargs, result) -> bool:
    ic_result = args[0]
    extra_vars = args[1]
    if not isinstance(result, list):
        return False
    if not ic_result.available or not ic_result.strong_signals:
        return result == extra_vars
    strong = set(ic_result.strong_signals)
    expected = [v for v in extra_vars if v in strong or v in _ALWAYS_KEEP]
    return result == expected


def _ensures_profile(args, _kwargs, result) -> bool:
    obj = args[0]
    if not isinstance(result, dict):
        return False
    if not obj.available:
        return result == {"available": False, "error": obj.error}
    if result.get("available") is not True:
        return False
    # the serialiser truncates: 10 names, 20 matrix rows
    if len(result["strong_signals"]) != min(10, len(obj.strong_signals)):
        return False
    if len(result["weak_signals"]) != min(10, len(obj.weak_signals)):
        return False
    if len(result["ic_matrix"]) != min(20, len(obj.ic_matrix)):
        return False
    return result["signal_speeds"] == obj.signal_speeds


_SPEED_CASES = tuple(
    (n,)
    for n in (
        "current_ratio",
        "inst_flow_momentum",
        "return_1d",
        "unknown_ratio_thing",
        "some_margin",
        "pead_signal",
        "sue_score",
        "vol_21d",
        "adx_14",
        "frobnicate",
        "MACD_signal",
        "z_score_x",
        "fh_composite_score",
    )
)

_FILTER_CASES = (
    (_result(False, []), ["a", "b"]),
    (_result(True, []), ["a", "b"]),
    (_result(True, ["a", "zzz"]), ["a", "b", "fh_composite_score", "survival_probability"]),
    (_result(True, ["x"]), ["x", "online_change_score", "stability_score_21d", "nope"]),
)

_SPEED_CONTRACT = Contract(
    name="classify_signal_speed", requires=None, ensures=_ensures_speed, cases=_SPEED_CASES
)
_FILTER_CONTRACT = Contract(
    name="get_ic_weighted_signals", requires=None, ensures=_ensures_filter, cases=_FILTER_CASES
)
_PROFILE_CONTRACT = Contract(
    name="to_profile_dict", requires=None, ensures=_ensures_profile, cases=((SignalICResult(),),)
)


def test_the_three_contracts_hold():
    assert _SPEED_CONTRACT.check(classify_signal_speed) == len(_SPEED_CASES)
    assert _FILTER_CONTRACT.check(get_ic_weighted_signals) == len(_FILTER_CASES)
    assert _PROFILE_CONTRACT.check(SignalICResult.to_profile_dict) == 1


def test_the_speed_classifier_answers_only_the_three_labels():
    for name in ("current_ratio", "whatever", "return_1d"):
        assert classify_signal_speed(name) in {"slow", "medium", "fast"}
    assert classify_signal_speed("current_ratio") == "slow"
    assert classify_signal_speed("inst_flow_momentum") == "medium"
    assert classify_signal_speed("return_1d") == "fast"


def test_the_heuristics_cover_an_unknown_name_and_default_to_medium():
    assert classify_signal_speed("unknown_ratio_thing") == "slow"
    assert classify_signal_speed("pead_signal") == "medium"
    assert classify_signal_speed("vol_21d") == "fast"
    assert classify_signal_speed("frobnicate") == "medium", "the conservative default"


def test_every_real_score_column_is_in_the_table():
    """The `score` -> slow heuristic must not shadow a real score column."""
    for name in ("sue_score", "sentiment_score", "fh_composite_score"):
        assert name in _SIGNAL_SPEED, name
    assert classify_signal_speed("sue_score") == "medium"
    assert classify_signal_speed("sentiment_score") == "medium"


def test_no_filtering_when_ic_was_not_computed():
    assert get_ic_weighted_signals(_result(False, []), ["a", "b"]) == ["a", "b"]
    assert get_ic_weighted_signals(_result(True, []), ["a", "b"]) == ["a", "b"]


def test_the_five_always_keep_names_survive_the_filter():
    got = get_ic_weighted_signals(
        _result(True, ["a"]),
        ["a", "b", "survival_probability", "company_survival_mode_flag", "fh_composite_score"],
    )
    assert "a" in got
    assert "b" not in got, "a low-IC variable was not pruned"
    for name in (
        "survival_probability",
        "company_survival_mode_flag",
        "fh_composite_score",
    ):
        assert name in got, f"{name} was pruned despite being always-keep"


def test_the_profile_dict_serialises_and_truncates():
    unavailable = SignalICResult(error="boom")
    assert unavailable.to_profile_dict() == {"available": False, "error": "boom"}
    big = SignalICResult(
        available=True,
        strong_signals=[f"s{i}" for i in range(15)],
        weak_signals=[f"w{i}" for i in range(12)],
        ic_matrix={f"s{i}": {"5": 0.123456} for i in range(25)},
        signal_speeds={"s0": "slow"},
    )
    got = big.to_profile_dict()
    assert got["available"] is True
    assert len(got["strong_signals"]) == 10
    assert len(got["weak_signals"]) == 10
    assert len(got["ic_matrix"]) == 20
    assert got["ic_matrix"]["s0"]["5"] == 0.1235
    assert got["signal_speeds"] == {"s0": "slow"}


def test_the_contract_refuses_a_body_that_prunes_the_always_keep_names():
    def prunes_everything_unless_strong(
        ic_result: SignalICResult, extra_vars: list[str]
    ) -> list[str]:
        """The pre-contract shortcut: filter purely by `strong_signals`."""
        if not ic_result.available or not ic_result.strong_signals:
            return extra_vars
        strong = set(ic_result.strong_signals)
        return [v for v in extra_vars if v in strong]

    try:
        _FILTER_CONTRACT.check(prunes_everything_unless_strong)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the body that prunes the always-keep set.
        pass
    else:
        raise AssertionError("the clause accepted a body that prunes the always-keep names")
    assert not _ensures_filter(
        (_result(True, ["a"]), ["a", "survival_probability"]),
        {},
        prunes_everything_unless_strong(_result(True, ["a"]), ["a", "survival_probability"]),
    ), "the clause accepted a pruned survival_probability"
