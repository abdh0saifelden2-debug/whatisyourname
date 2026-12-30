"""R481: two-hundred-and-seventy-third contract -- `operator1.models.game_theory`:
`_cournot_analysis`, `_stackelberg_analysis`, `_competitive_pressure`,
`_classify_market`.

All four take a `CompetitorProfile` target plus a list of competitor profiles
and return the equilibrium / leadership / pressure / structure results.

* `_cournot_analysis(target, competitors)`: fewer than 2 firms or a non-positive
  target revenue -> the empty `CournotResult`. Else the cost proxy is
  `revenue * (1 - margin) / max(revenue, 1)` -- which **simplifies to
  `1 - margin`** for a positive margin (a ratio, not a per-unit cost) -- and the
  default for a non-positive margin is **0.8**. With `a = 1.0`,
  `b = 1 / (n + 1)`, each firm's `q = max(0, (a - c) / (b * (n + 1)))`, the shares
  are `q / sum(q)` (or `1 / n` when the total is 0), the price is
  `max(0, a - b * sum(q))`, and the target's profit is
  `(price - cost) * q_target * total_revenue`.
* `_stackelberg_analysis(target, competitors)`: no competitors -> **"monopoly"**
  with score **1.0**. Else `leadership = 0.4 * cap_score + 0.4 * rev_score + 0.2
  * margin_score`, where `cap_score = 1 - (cap_rank - 1) / max(n - 1, 1)`,
  `rev_score` the same on revenue, and `margin_score = clip(0.5 + margin_adv *
  5, 0, 1)` with `margin_adv = target.margin - median(competitor margins)`; the
  role is **"leader" when leadership >= 0.6** else "follower".
* `_competitive_pressure(target, competitors)`: no competitors -> `(0.0,
  "monopoly")`. Else `0.3 * count_pressure + 0.4 * share_pressure + 0.3 *
  margin_pressure` clipped to [0, 1], where `count_pressure = 1 - 1 / (1 + n/5)`,
  `share_pressure = 1 - min(1, share * 3)` (0.5 when the share is 0), and
  `margin_pressure = max(0, 1 - target_margin / mean_competitor_margin)` (0.3
  when either margin is unavailable). Labels: >= 0.7 high_pressure, >= 0.4
  moderate_pressure, else low_pressure.
* `_classify_market(target, competitors)`: `cr4 = sum(top 4 shares)` (or all
  shares when fewer than 4 firms); no competitors -> "monopoly"; else >= 0.8
  tight_oligopoly, >= 0.5 loose_oligopoly, else competitive.

Measured and pinned (target T: cap 1000, rev 100, margin 0.2, share 0.3; A: 500,
50, 0.1, 0.2; B: 2000, 200, 0.3, 0.5):

* cournot: shares **{T: 0.3333, A: 0.1667, B: 0.5}**, price **0.85**, target
  profit **3.5**, quantity advantage **False**; a solo target -> price 0.0; a
  zero-revenue target -> 0.0;
* stackelberg: **"follower"**, score **0.5**, cap rank 2, revenue rank 2, margin
  advantage **0.0**; a solo target -> **"monopoly"** score 1.0;
* pressure: **0.1257 "low_pressure"**; a solo target -> `(0.0, "monopoly")`; with
  9 equal 0.1-share competitors (both margins 0.2), a 0.05 share -> **0.5329
  moderate_pressure**, a 0.3 share -> 0.2329 low_pressure;
* market: the 3-firm frame -> **cr4 1.0 "tight_oligopoly"**; a solo target ->
  `(0.3, "monopoly")`; 5 equal firms -> (0.8, tight_oligopoly); 10 equal firms
  -> **(0.4, "competitive")**.

**Discriminating cases:** the `1 - margin` cost proxy, the 0.6 leader
threshold, the three pressure bands and the CR4 cut-offs.

NOT pinned here: `_extract_competitor_profiles`, `analyze_competitive_dynamics`.
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.models.game_theory import (
    CompetitorProfile,
    _classify_market,
    _competitive_pressure,
    _cournot_analysis,
    _stackelberg_analysis,
)

_T = CompetitorProfile(
    name="T", market_cap=1000.0, revenue=100.0, operating_margin=0.2, market_share=0.3
)
_C1 = CompetitorProfile(
    name="A", market_cap=500.0, revenue=50.0, operating_margin=0.1, market_share=0.2
)
_C2 = CompetitorProfile(
    name="B", market_cap=2000.0, revenue=200.0, operating_margin=0.3, market_share=0.5
)
_ZERO = CompetitorProfile(name="Z", revenue=0.0)
# competitor with operating_margin 0.0 -> the DEFAULT cost 0.8 applies (the
# `operating_margin > 0` guard); a wrong default changes both shares.
_ZMARGIN = CompetitorProfile(name="A0", revenue=50.0, operating_margin=0.0)
_PAIR = [_C1, _C2]
_SOLO = []

# 9 equal 0.1-share competitors (with margin 0.2 for the margin factor)
_NINE = [CompetitorProfile(name=f"C{i}", market_share=0.1, operating_margin=0.2) for i in range(9)]
_LOW_SHARE = CompetitorProfile(name="L", market_share=0.05, operating_margin=0.2)
_MID_SHARE = CompetitorProfile(name="M", market_share=0.3, operating_margin=0.2)

_FIVE_T = CompetitorProfile(name="T5", market_share=0.2)
_FIVE = [CompetitorProfile(name=f"F{i}", market_share=0.2) for i in range(4)]
_TEN_T = CompetitorProfile(name="T10", market_share=0.1)
_TEN = [CompetitorProfile(name=f"G{i}", market_share=0.1) for i in range(9)]
_DUO_T = CompetitorProfile(name="D", market_share=0.5)
_DUO = [CompetitorProfile(name="E", market_share=0.5)]


def _close(a, b, tol=1e-6) -> bool:
    return abs(float(a) - float(b)) <= tol


_COURNOT_CONTRACT = Contract(
    name="_cournot_analysis",
    requires=None,
    ensures=lambda args, _kwargs, result: _cournot_ok(result, args),
    cases=((_T, _PAIR), (_T, _SOLO), (_ZERO, _PAIR), (_T, [_ZMARGIN])),
)


def _cournot_ok(result, args) -> bool:
    if args[1] is _PAIR and args[0] is _T:
        return (
            _close(result.equilibrium_price, 0.85)
            and _close(result.target_equilibrium_profit, 3.5)
            and not result.target_has_quantity_advantage
            and _close(result.equilibrium_shares["T"], 1.0 / 3.0, 1e-4)
            and _close(result.equilibrium_shares["A"], 1.0 / 6.0, 1e-4)
            and _close(result.equilibrium_shares["B"], 0.5, 1e-4)
        )
    if args[0] is _T and args[1] and args[1][0] is _ZMARGIN:
        # both firms have cost 0.8 -> equal quantities -> 0.5/0.5 shares
        return (
            _close(result.equilibrium_shares["T"], 0.5, 1e-9)
            and _close(result.equilibrium_shares["A0"], 0.5, 1e-9)
            and _close(result.equilibrium_price, 1.0 - (1.0 / 3.0) * 0.4, 1e-9)
        )
    return _close(result.equilibrium_price, 0.0) and result.equilibrium_shares == {}


_STACK_CONTRACT = Contract(
    name="_stackelberg_analysis",
    requires=None,
    ensures=lambda args, _kwargs, result: _stack_ok(result, args),
    cases=((_T, _PAIR), (_T, _SOLO)),
)


def _stack_ok(result, args) -> bool:
    if args[1] is _SOLO:
        return result.target_role == "monopoly" and _close(result.leadership_score, 1.0)
    return (
        result.target_role == "follower"
        and _close(result.leadership_score, 0.5)
        and result.market_cap_rank == 2
        and result.revenue_rank == 2
        and _close(result.margin_advantage, 0.0)
    )


_PRESSURE_CONTRACT = Contract(
    name="_competitive_pressure",
    requires=None,
    ensures=lambda args, _kwargs, result: _pressure_ok(result, args),
    cases=((_T, _PAIR), (_T, _SOLO), (_LOW_SHARE, _NINE), (_MID_SHARE, _NINE)),
)


def _pressure_ok(result, args) -> bool:
    pressure, label = result
    if args[1] is _SOLO:
        return _close(pressure, 0.0) and label == "monopoly"
    if args[0] is _T:
        return _close(pressure, 0.1257, 1e-4) and label == "low_pressure"
    if args[0] is _LOW_SHARE:
        return _close(pressure, 0.5329, 1e-3) and label == "moderate_pressure"
    return _close(pressure, 0.2329, 1e-3) and label == "low_pressure"


_MARKET_CONTRACT = Contract(
    name="_classify_market",
    requires=None,
    ensures=lambda args, _kwargs, result: _market_ok(result, args),
    cases=((_T, _PAIR), (_T, _SOLO), (_FIVE_T, _FIVE), (_TEN_T, _TEN), (_DUO_T, _DUO)),
)


def _market_ok(result, args) -> bool:
    cr4, structure = result
    if args[1] is _SOLO:
        return _close(cr4, 0.3) and structure == "monopoly"
    if args[1] is _PAIR:
        return _close(cr4, 1.0) and structure == "tight_oligopoly"
    if args[1] is _FIVE:
        return _close(cr4, 0.8) and structure == "tight_oligopoly"
    if args[1] is _TEN:
        return _close(cr4, 0.4) and structure == "competitive"
    return _close(cr4, 1.0) and structure == "tight_oligopoly"


def test_the_cournot_contract_holds():
    assert _COURNOT_CONTRACT.check(_cournot_analysis) == 4


def test_the_contract_refuses_a_body_that_returns_zero_price():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    A body that always returns the empty CournotResult (price 0, no shares) is
    wrong for the (target, pair) case, whose equilibrium price is 0.85. The plain
    value assertions would not see it; the clause must raise.
    """

    def broken_body(target, competitors):
        # a real body that ignores the inputs and answers the empty result
        assert target is not None and competitors is not None
        return _cournot_analysis(_ZERO, _SOLO)

    try:
        _COURNOT_CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted a body that returns the empty result")


def test_the_cournot_equilibrium():
    r = _cournot_analysis(_T, _PAIR)
    assert _close(r.equilibrium_price, 0.85)
    assert _close(r.target_equilibrium_profit, 3.5)
    assert not r.target_has_quantity_advantage
    assert _close(r.equilibrium_shares["T"], 1.0 / 3.0, 1e-4)
    assert _close(r.equilibrium_shares["A"], 1.0 / 6.0, 1e-4)
    assert _close(r.equilibrium_shares["B"], 0.5, 1e-4)


def test_the_cournot_guards():
    assert _cournot_analysis(_T, _SOLO).equilibrium_shares == {}
    assert _cournot_analysis(_ZERO, _PAIR).equilibrium_price == 0.0


def test_the_default_cost_applies_to_a_zero_margin():
    r = _cournot_analysis(_T, [_ZMARGIN])
    assert _close(r.equilibrium_shares["T"], 0.5, 1e-9)
    assert _close(r.equilibrium_shares["A0"], 0.5, 1e-9)


def test_the_cournot_cost_proxy_is_one_minus_margin():
    # the cost proxy reduces to (1 - margin); a 0.2 margin -> 0.8 cost, and the
    # equilibrium quantity follows q = (1 - c) / (b * (n + 1)) with b = 1/(n+1)
    r = _cournot_analysis(_T, _PAIR)
    # T: c = 0.8 -> q = 0.2 * 3 = 0.6; A: c = 0.9 -> 0.3; B: c = 0.7 -> 0.9
    # shares: 0.6/1.8 = 1/3, 0.3/1.8 = 1/6, 0.9/1.8 = 1/2
    assert _close(r.equilibrium_shares["T"], 0.6 / 1.8, 1e-9)
    assert _close(r.equilibrium_shares["A"], 0.3 / 1.8, 1e-9)
    assert _close(r.equilibrium_shares["B"], 0.9 / 1.8, 1e-9)


def test_the_stackelberg_contract_holds():
    assert _STACK_CONTRACT.check(_stackelberg_analysis) == 2


def test_the_stackelberg_values():
    s = _stackelberg_analysis(_T, _PAIR)
    assert s.target_role == "follower"
    assert _close(s.leadership_score, 0.5)
    assert s.market_cap_rank == 2 and s.revenue_rank == 2
    assert _close(s.margin_advantage, 0.0)
    solo = _stackelberg_analysis(_T, _SOLO)
    assert solo.target_role == "monopoly" and solo.leadership_score == 1.0


def test_the_pressure_contract_holds():
    assert _PRESSURE_CONTRACT.check(_competitive_pressure) == 4


def test_the_pressure_bands():
    assert _competitive_pressure(_T, _SOLO) == (0.0, "monopoly")
    p, label = _competitive_pressure(_T, _PAIR)
    assert _close(p, 0.1257, 1e-4) and label == "low_pressure"
    p2, l2 = _competitive_pressure(_LOW_SHARE, _NINE)
    assert _close(p2, 0.5329, 1e-3) and l2 == "moderate_pressure"
    p3, l3 = _competitive_pressure(_MID_SHARE, _NINE)
    assert _close(p3, 0.2329, 1e-3) and l3 == "low_pressure"


def test_the_market_contract_holds():
    assert _MARKET_CONTRACT.check(_classify_market) == 5


def test_the_market_structure():
    assert _classify_market(_T, _PAIR) == (1.0, "tight_oligopoly")
    assert _classify_market(_T, _SOLO) == (0.3, "monopoly")
    cr4, st = _classify_market(_FIVE_T, _FIVE)
    assert _close(cr4, 0.8) and st == "tight_oligopoly"
    cr4b, stb = _classify_market(_TEN_T, _TEN)
    assert _close(cr4b, 0.4) and stb == "competitive"
    # a duopoly sums both shares into CR4 = 1.0 -> tight_oligopoly
    assert _classify_market(_DUO_T, _DUO) == (1.0, "tight_oligopoly")
