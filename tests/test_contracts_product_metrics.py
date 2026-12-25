"""R351: hundred-and-sixteenth contract -- `product_metrics`: the segment-concentration
HHI, the cannibalization rate and the net-new-revenue fraction.

The docstrings state the formulas verbatim:

    _compute_hhi: "HHI = sum of squared revenue shares. Range: 1/N (perfectly
    diversified) to 1.0 (single segment)."

    _compute_cannibalization: "Measures overlap: segments that grew at the expense of
    others. Returns 0-1 where 1 = all growth came from cannibalizing other segments."

    _compute_net_new_revenue_pct: "Fraction of current revenue from segments not in prior
    period."

Measured and pinned:

* **HHI**: `{}` and a zero-total dict both return **1.0** ("No data -> assume
  concentrated"); a single segment is **1.0**; two equal segments are **0.5**; three equal
  segments are **0.3333**; and the shares use **`abs(v)`**, so a `-50 / +50` dict scores
  **0.5**, not 1.0;
* **cannibalization**: `{}` gives **0.0**; a symmetric share swap (`60/40` <-> `40/60`)
  gives **1.0**; no change gives **0.0**; and a case where one segment grew without any
  other losing gives ~1.0 (the `min(gained, lost) / max(gained, lost)` ratio);
* **net-new**: `{}` -> 0.0; a new segment worth half of current revenue -> **0.5**; no new
  segment -> **0.0**;
* `_compute_geo_hhi` on a `{US: 60, CN: 40}` dict gives **0.52** and `{}` gives **0.0**
  (a different empty-case convention from the segment HHI -- measured, not assumed).

**The discriminating case is the `abs` on the HHI TOTAL.** A body that summed the signed
values would still return a number in [0, 1] for every all-positive dict, and would give
**1.0 instead of 0.5** for `{-50, +50}` (the shares would be -1 and +1, whose squares sum
to 2 then clamp nowhere). Measured: the per-share `abs` is NOT the discriminator (the
square removes its sign), which a first falsification of mine proved by passing -- the
clause now pins the signed-total case.

NOT pinned here: `compute_product_metrics`' DataFrame assembly, `_estimate_china_pct` and
the network fetchers (`fetch_trade_policy_uncertainty`).
"""

from __future__ import annotations

from operator1.contracts import Contract, ContractViolation
from operator1.features.product_metrics import (
    _compute_cannibalization,
    _compute_geo_hhi,
    _compute_hhi,
    _compute_net_new_revenue_pct,
)


def _ensures_hhi(args, _kwargs, result) -> bool:
    segments = args[0]
    if not isinstance(result, float):
        return False
    # THE RULE: the documented range, and the empty/zero-total convention is 1.0
    if not 0.0 <= result <= 1.0:
        return False
    if not segments:
        return result == 1.0
    total = sum(abs(v) for v in segments.values())
    if total < 1e-9:
        return result == 1.0
    # THE RULE: shares use |v|, so a negative entry cannot make a share > 1
    shares = [abs(v) / total for v in segments.values()]
    return abs(result - sum(s**2 for s in shares)) < 1e-12


def _ensures_cannibalization(args, _kwargs, result) -> bool:
    current = args[0]
    prior = args[1]
    if not isinstance(result, float):
        return False
    if not 0.0 <= result <= 1.0:
        return False
    if not current or not prior:
        return result == 0.0
    cur_total = sum(abs(v) for v in current.values())
    pri_total = sum(abs(v) for v in prior.values())
    if cur_total < 1e-9 or pri_total < 1e-9:
        return result == 0.0
    gained = 0.0
    lost = 0.0
    for name in set(current) | set(prior):
        delta = abs(current.get(name, 0.0)) / cur_total - abs(prior.get(name, 0.0)) / pri_total
        if delta > 0:
            gained += delta
        else:
            lost += abs(delta)
    if max(gained, lost) < 1e-9:
        return result == 0.0
    return abs(result - min(gained, lost) / max(gained, lost)) < 1e-12


def _ensures_net_new(args, _kwargs, result) -> bool:
    current = args[0]
    prior = args[1]
    if not isinstance(result, float):
        return False
    if not current:
        return result == 0.0
    total = sum(abs(v) for v in current.values())
    if total < 1e-9:
        return result == 0.0
    new_rev = sum(abs(v) for name, v in current.items() if name not in prior)
    return abs(result - new_rev / total) < 1e-12


_HHI_CASES = (
    ({},),
    ({"a": 100.0},),
    ({"a": 50.0, "b": 50.0},),
    ({"a": 1.0, "b": 1.0, "c": 1.0},),
    ({"a": 0.0, "b": 0.0},),
    ({"a": -50.0, "b": 50.0},),
)
_CANNIBALIZATION_CASES = (
    ({}, {}),
    ({"a": 60.0, "b": 40.0}, {"a": 40.0, "b": 60.0}),
    ({"a": 50.0, "b": 50.0}, {"a": 50.0, "b": 50.0}),
    ({"a": 80.0, "b": 40.0}, {"a": 40.0, "b": 40.0}),
    ({"a": 0.0}, {"a": 0.0}),
)
_NET_NEW_CASES = (
    ({}, {}),
    ({"a": 50.0, "b": 50.0}, {"a": 50.0}),
    ({"a": 50.0}, {"a": 50.0}),
    ({"a": 0.0}, {"a": 50.0}),
)

HHI_CONTRACT = Contract(name="_compute_hhi", requires=None, ensures=_ensures_hhi, cases=_HHI_CASES)
CANNIBALIZATION_CONTRACT = Contract(
    name="_compute_cannibalization",
    requires=None,
    ensures=_ensures_cannibalization,
    cases=_CANNIBALIZATION_CASES,
)
NET_NEW_CONTRACT = Contract(
    name="_compute_net_new_revenue_pct",
    requires=None,
    ensures=_ensures_net_new,
    cases=_NET_NEW_CASES,
)


def test_the_three_contracts_hold():
    assert HHI_CONTRACT.check(_compute_hhi) == len(_HHI_CASES)
    assert CANNIBALIZATION_CONTRACT.check(_compute_cannibalization) == len(_CANNIBALIZATION_CASES)
    assert NET_NEW_CONTRACT.check(_compute_net_new_revenue_pct) == len(_NET_NEW_CASES)


def test_the_hhi_matches_the_squared_shares_formula():
    assert _compute_hhi({}) == 1.0
    assert _compute_hhi({"a": 100.0}) == 1.0
    assert _compute_hhi({"a": 50.0, "b": 50.0}) == 0.5
    assert abs(_compute_hhi({"a": 1.0, "b": 1.0, "c": 1.0}) - 1.0 / 3.0) < 1e-9
    assert _compute_hhi({"a": 0.0, "b": 0.0}) == 1.0


def test_the_hhi_sums_the_absolute_values_of_the_segments():
    """The discriminating rule: a negative entry is still a share (total uses abs)."""
    got = _compute_hhi({"a": -50.0, "b": 50.0})
    assert abs(got - 0.5) < 1e-12, got


def test_the_cannibalization_is_the_gained_lost_ratio():
    assert _compute_cannibalization({}, {}) == 0.0
    assert (
        abs(_compute_cannibalization({"a": 60.0, "b": 40.0}, {"a": 40.0, "b": 60.0}) - 1.0) < 1e-9
    )
    assert _compute_cannibalization({"a": 50.0, "b": 50.0}, {"a": 50.0, "b": 50.0}) == 0.0


def test_the_net_new_fraction_is_the_unseen_segments_share():
    assert _compute_net_new_revenue_pct({}, {}) == 0.0
    assert abs(_compute_net_new_revenue_pct({"a": 50.0, "b": 50.0}, {"a": 50.0}) - 0.5) < 1e-9
    assert _compute_net_new_revenue_pct({"a": 50.0}, {"a": 50.0}) == 0.0


def test_the_geo_hhi_has_its_own_empty_convention():
    """Measured: `_compute_geo_hhi({})` is 0.0, unlike the segment HHI's 1.0."""
    assert _compute_geo_hhi({}) == 0.0
    assert abs(_compute_geo_hhi({"US": 60.0, "CN": 40.0}) - 0.52) < 1e-9


def test_the_contract_refuses_a_body_that_uses_signed_shares():
    def signed_hhi(segments: dict[str, float]) -> float:
        """The pre-contract shortcut: `v / total` without `abs`."""
        if not segments:
            return 1.0
        total = sum(segments.values())
        if abs(total) < 1e-9:
            return 1.0
        shares = [v / total for v in segments.values()]
        return float(sum(s**2 for s in shares))

    try:
        HHI_CONTRACT.check(signed_hhi)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the signed-share body.
        pass
    else:
        raise AssertionError("the clause accepted a body that uses signed shares")
    segments = {"a": -50.0, "b": 50.0}
    assert not _ensures_hhi((segments,), {}, signed_hhi(segments)), (
        "the clause accepted a signed-share HHI"
    )
