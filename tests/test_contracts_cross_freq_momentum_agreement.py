"""R518: three-hundred-and-eleventh contract -- `operator1.models.frequency_fusion.
_compute_cross_frequency_momentum`, the cross-frequency momentum signal
(Moskowitz, Ooi & Pedersen 2012).

**DEFECT FOUND AND FIXED (R518): a perfectly split direction set reported 100%
agreement -- "all frequencies agree" for a set that cancels out.**

The function weights each frequency's trend direction (`up`=+1, `down`=-1,
`flat`=0) by horizon (`A`=5, `Q`=4, `M`=3, `W`=2, `D`=1) and returns
(score, agreement, reversal). The agreement term was::

    majority_sign = 1 if score > 0 else (-1 if score < 0 else 0)
    n_agree = sum(1 for s in signs.values() if s == majority_sign) if majority_sign != 0 else len(signs)

so when the weighted score is exactly 0 (the frequencies CANCEL) it took the
`else len(signs)` branch and credited every frequency as agreeing with a
majority that does not exist.

Measured before the fix, with `A=up, Q=down, M=flat, W=down, D=up`
(weighted sum 5 - 4 + 0 - 2 + 1 = 0):

| input | score | agreement |
|---|---|---|
| perfectly split | 0.0 | **1.0** |
| all flat | 0.0 | **1.0** |

After the fix both report **0.0** agreement; a unanimous set still reports 1.0
and a one-sided mixed set still reports its ratio (2/3 -> 0.667, 1/2 -> 0.5).
The agreement ratio counts frequencies sharing the majority DIRECTION, and with
no direction there is nothing to share.

The result is serialised as `cross_freq_direction_agreement` and rendered by the
report as "**Agreement Ratio:** 100%" (gated on a non-zero score, so the
rendered exposure is limited -- the function's own contract was still false).

Pinned (clause 24 / Rattle): `requires` states each result carries a
`trend_direction`; `ensures` states the RULE -- the score is the weighted mean of
the signs clipped to [-1, 1], and the agreement is the fraction sharing the
majority sign, which is 0 when there is no majority sign. The case table
includes the cancelling set that discriminates; the last test substitutes the
pre-fix body and REQUIRES THE CLAUSE to refuse it.

NOT pinned here: the reversal flag (unchanged) and the weights themselves.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.models.frequency_fusion import _compute_cross_frequency_momentum

_WEIGHTS = {"A": 5, "Q": 4, "M": 3, "W": 2, "D": 1}


class _Res:
    """A minimal frequency result with only the field this function reads."""

    def __init__(self, trend_direction: str) -> None:
        self.trend_direction = trend_direction


# The discriminating input: weighted sum 5 - 4 + 0 - 2 + 1 = 0 (cancels).
_SPLIT = {
    "A": _Res("up"),
    "Q": _Res("down"),
    "M": _Res("flat"),
    "W": _Res("down"),
    "D": _Res("up"),
}
_ALL_UP = {f: _Res("up") for f in ("A", "Q", "M", "W", "D")}
_ALL_FLAT = {f: _Res("flat") for f in ("A", "Q", "M", "W", "D")}
_ONE_SIDED = {"A": _Res("up"), "D": _Res("down")}


def _signs(results: dict) -> dict[str, int]:
    out: dict[str, int] = {}
    for freq, result in results.items():
        td = getattr(result, "trend_direction", None)
        out[freq] = 1 if td == "up" else (-1 if td == "down" else 0)
    return out


def _rule(results: dict) -> tuple[float, float]:
    """The RULE: (score, agreement) from the directions and the weights."""
    signs = _signs(results)
    total_w = sum(_WEIGHTS.get(f, 1) for f in signs)
    score = sum(signs[f] * _WEIGHTS.get(f, 1) for f in signs) / max(total_w, 1)
    score = max(-1.0, min(1.0, score))
    majority = 1 if score > 0 else (-1 if score < 0 else 0)
    # no majority sign => nothing shares it => agreement 0
    n_agree = sum(1 for s in signs.values() if s == majority) if majority != 0 else 0
    return score, n_agree / max(len(signs), 1)


def _requires(results) -> bool:
    return isinstance(results, dict) and len(results) > 0


def _ensures(args, _kwargs, result) -> bool:
    """The RULE, not a shape."""
    results = args[0]
    if not results:
        return True
    score, agreement, _reversal = result
    exp_score, exp_agree = _rule(results)
    if abs(score - exp_score) > 1e-9:
        return False
    if abs(agreement - exp_agree) > 1e-9:
        return False
    return 0.0 <= agreement <= 1.0 and -1.0 <= score <= 1.0


_CONTRACT = Contract(
    name="_compute_cross_frequency_momentum",
    requires=_requires,
    ensures=_ensures,
    cases=((_SPLIT,), (_ALL_UP,), (_ALL_FLAT,), (_ONE_SIDED,)),
)


def test_the_contract_holds():
    assert _CONTRACT.check(_compute_cross_frequency_momentum) == 4


def test_a_cancelling_split_reports_no_agreement():
    """The discriminator: pre-fix this was (0.0, 1.0, False)."""
    score, agreement, reversal = _compute_cross_frequency_momentum(_SPLIT)
    assert score == 0.0
    assert agreement == 0.0
    assert reversal is False


def test_all_flat_reports_no_agreement():
    score, agreement, _ = _compute_cross_frequency_momentum(_ALL_FLAT)
    assert score == 0.0
    assert agreement == 0.0


def test_a_unanimous_set_still_reports_full_agreement():
    score, agreement, _ = _compute_cross_frequency_momentum(_ALL_UP)
    assert score == 1.0
    assert agreement == 1.0


def test_a_one_sided_mixed_set_still_reports_its_ratio():
    score, agreement, reversal = _compute_cross_frequency_momentum(_ONE_SIDED)
    assert abs(score - 2.0 / 3.0) < 1e-9
    assert agreement == 0.5
    assert reversal is True


def test_the_agreement_is_always_a_fraction():
    for results in (_SPLIT, _ALL_UP, _ALL_FLAT, _ONE_SIDED):
        _score, agreement, _ = _compute_cross_frequency_momentum(results)
        assert 0.0 <= agreement <= 1.0


def test_the_contract_refuses_the_len_signs_branch():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    The broken body is the pre-fix one: a zero score credits every frequency as
    agreeing.
    """

    def broken_body(results):
        score, _agreement, reversal = _compute_cross_frequency_momentum(results)
        signs = _signs(results)
        majority = 1 if score > 0 else (-1 if score < 0 else 0)
        n_agree = sum(1 for s in signs.values() if s == majority) if majority != 0 else len(signs)
        return score, n_agree / max(len(signs), 1), reversal

    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted the len(signs) agreement branch")
