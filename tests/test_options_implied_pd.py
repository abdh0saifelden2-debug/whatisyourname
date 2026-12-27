"""HF method 1.3 -- options-implied default probability (Carr & Wu 2011), ported from `py_vollib`.

Why these tests exist
---------------------
Method 1.3 was the *last* of two unimplemented HF methods (R43). The plan's own instruction said
"new function in `advanced_methods.py`", but comparison against the donor showed that is the wrong
layer: by the time the advanced-method pass runs, the raw put surface is gone. `OptionsSignalResult`
keeps **7 aggregates** and `to_profile_dict()` exposes no strike or price, so the strikes and
prices the method needs do not exist there.

`_load_options_inputs` does pass `chain.puts` through **untouched**, so the surface is still alive
inside `compute_options_signals`. The computation therefore lives there, and the persisted fields
carry the answer out for later consumers.

What the donor contributed, and what is asserted here
----------------------------------------------------
`py_vollib` (`vollib/black_scholes/__init__.py`, `vollib/black_scholes/implied_volatility.py`)
supplies two transferable ideas, read at source:

1. **Price->sigma is an inversion, not a fit.** We consume the vendor's `impliedVolatility` instead,
   since the chain already carries it -- so this port does not re-implement Jäckel's routine.
2. **Range-reject before trusting a quote.** The donor raises `PriceIsAboveMaximum` /
   `PriceIsBelowIntrinsic` when a price lies outside the no-arbitrage range. A put's price can
   never exceed its discounted strike, so a quote above `K*D` is bad data. `test_..._rejects...`
   pins that a single such quote is skipped rather than averaged in.

The economic identity asserted by the known-answer test: a put priced as ``p * K * D`` implies a
risk-neutral probability ``p`` of finishing below ``K``, so the mean over strikes recovers the
``p``s used to build the fixture.

What is deliberately NOT claimed
---------------------------------
`implied_pd_tail` is a **risk-neutral** probability, not a physical default frequency -- it carries
a risk premium. It is named so it cannot be confused with Merton's structural
`default_probability`, and `test_..._is_not_named_like_merton` pins the distinction.
"""

from __future__ import annotations

import math

import pandas as pd
import pytest

from operator1.features.options_signals import (
    _PD_OTM_MONEYNESS,
    _PD_RISK_FREE_RATE,
    OptionsSignalResult,
    _compute_implied_default_probability,
)

_SPOT = 100.0
_T = 0.25


def _chain(entries: list[tuple[float, float, int]]) -> pd.DataFrame:
    """Build a put chain whose prices encode a KNOWN implied probability.

    Each entry is ``(strike, target_probability, open_interest)``; the stored price is
    ``p * K * D``, which by construction implies exactly ``p``.
    """
    discount = math.exp(-_PD_RISK_FREE_RATE * _T)
    return pd.DataFrame(
        [{"strike": k, "lastPrice": p * k * discount, "openInterest": oi} for k, p, oi in entries]
    )


# ---------------------------------------------------------------------------
# 1. The known-answer identity
# ---------------------------------------------------------------------------


def test_the_implied_probability_matches_the_construction() -> None:
    """The load-bearing test: prices built from p must return p."""
    chain = _chain([(85.0, 0.10, 50), (80.0, 0.08, 50), (70.0, 0.05, 50)])
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    # The helper rounds to 6 decimals on purpose (bounded precision in the persisted value), so
    # the assertion is against the rounded construction rather than the raw quotient. An earlier
    # version used `rel=1e-6` on the unrounded mean and failed by 3.3e-8 -- the rounding is the
    # contract, not an approximation error.
    assert out["implied_pd_tail"] == round((0.10 + 0.08 + 0.05) / 3, 6)
    assert out["implied_pd_n_strikes"] == 3


def test_the_reported_strike_is_the_deepest_one_used() -> None:
    """`implied_pd_strike` names the tail the mean refers to, so it must be the lowest strike."""
    chain = _chain([(85.0, 0.10, 50), (70.0, 0.05, 50)])
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_strike"] == 70.0


def test_a_higher_probability_chain_reports_a_higher_value() -> None:
    """Monotone in the input, so the number tracks the economics rather than the row count."""
    cheap = _compute_implied_default_probability(_chain([(80.0, 0.02, 50)]), _SPOT, _T)
    dear = _compute_implied_default_probability(_chain([(80.0, 0.20, 50)]), _SPOT, _T)
    assert cheap["implied_pd_tail"] < dear["implied_pd_tail"]


# ---------------------------------------------------------------------------
# 2. The donor's range-rejection discipline
# ---------------------------------------------------------------------------


def test_an_impossible_price_is_rejected_not_averaged() -> None:
    """A put cannot cost more than its discounted strike; such a quote must be skipped.

    This is the donor's `PriceIsAboveMaximum` behaviour, and the reason it matters: with the bad
    quote averaged in, the result would be an inflated probability with no warning.
    """
    discount = math.exp(-_PD_RISK_FREE_RATE * _T)
    chain = pd.DataFrame(
        [
            {"strike": 85.0, "lastPrice": 85.0 * discount * 1.5, "openInterest": 50},  # impossible
            {"strike": 80.0, "lastPrice": 0.08 * 80.0 * discount, "openInterest": 50},
        ]
    )
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_n_strikes"] == 1, "the impossible quote was not skipped"
    assert out["implied_pd_tail"] == pytest.approx(0.08, rel=1e-6)


def test_a_negative_price_is_rejected() -> None:
    chain = _chain([(80.0, 0.08, 50)])
    chain.loc[0, "lastPrice"] = -1.0
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_tail"] is None
    assert out["implied_pd_n_strikes"] == 0


def test_a_zero_price_is_accepted_and_reads_as_zero() -> None:
    """Zero is a legal price (a worthless put). It must count as a measured 0, not as missing."""
    chain = _chain([(80.0, 0.0, 50), (70.0, 0.0, 50)])
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_tail"] == 0.0
    assert out["implied_pd_n_strikes"] == 2


# ---------------------------------------------------------------------------
# 3. Strike selection: deep OTM only, liquid only
# ---------------------------------------------------------------------------


def test_near_the_money_strikes_are_excluded() -> None:
    """A put at/above the money does not require a decline, so it is not a tail measurement."""
    chain = _chain([(99.0, 0.40, 50), (80.0, 0.08, 50)])  # 99 > spot*0.90
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_n_strikes"] == 1
    assert out["implied_pd_tail"] == pytest.approx(0.08, rel=1e-6)


def test_the_otm_threshold_is_the_documented_constant() -> None:
    """Pin the boundary so a silent change to it is a deliberate one."""
    assert _PD_OTM_MONEYNESS == 0.90
    at_threshold = _compute_implied_default_probability(
        _chain([(_SPOT * _PD_OTM_MONEYNESS, 0.10, 50)]), _SPOT, _T
    )
    assert at_threshold["implied_pd_n_strikes"] == 0, "the boundary is exclusive by design"


def test_illiquid_strikes_are_dropped_when_liquid_ones_exist() -> None:
    """Stale quotes on zero-interest strikes must not move the average."""
    chain = _chain([(85.0, 0.50, 0), (80.0, 0.08, 50)])
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_n_strikes"] == 1
    assert out["implied_pd_tail"] == pytest.approx(0.08, rel=1e-6)


def test_a_chain_with_no_open_interest_column_still_measures() -> None:
    """`openInterest` is optional; without it every OTM strike is usable."""
    chain = _chain([(85.0, 0.10, 50), (80.0, 0.08, 50)]).drop(columns=["openInterest"])
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_n_strikes"] == 2


# ---------------------------------------------------------------------------
# 4. Degenerate inputs return None instead of raising
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "frame", "spot", "t"),
    [
        ("empty frame", pd.DataFrame(), _SPOT, _T),
        ("no strike column", pd.DataFrame([{"x": 1}]), _SPOT, _T),
        ("no price column", pd.DataFrame([{"strike": 80.0}]), _SPOT, _T),
        ("no Time_to_expiry", _chain([(80.0, 0.08, 50)]), _SPOT, 0.0),
        ("negative_time", _chain([(80.0, 0.08, 50)]), _SPOT, -0.1),
        ("zero spot", _chain([(80.0, 0.08, 50)]), 0.0, _T),
        ("negative_spot", _chain([(80.0, 0.08, 50)]), -5.0, _T),
        ("all_strikes_above_the_money", _chain([(99.0, 0.1, 50)]), _SPOT, _T),
    ],
)
def test_degenerate_input_returns_none_without_raising(label, frame, spot, t) -> None:
    out = _compute_implied_default_probability(frame, spot, t)
    assert out["implied_pd_tail"] is None, label
    assert out["implied_pd_n_strikes"] == 0, label


def test_none_frame_is_handled() -> None:
    out = _compute_implied_default_probability(None, _SPOT, _T)
    assert out["implied_pd_tail"] is None


def test_a_nan_price_row_is_ignored_rather_than_poisoning_the_mean() -> None:
    chain = _chain([(85.0, 0.10, 50), (80.0, 0.08, 50)])
    chain.loc[1, "lastPrice"] = float("nan")
    out = _compute_implied_default_probability(chain, _SPOT, _T)
    assert out["implied_pd_tail"] == pytest.approx(0.10, rel=1e-6)
    assert out["implied_pd_n_strikes"] == 1


# ---------------------------------------------------------------------------
# 5. Naming and persistence
# ---------------------------------------------------------------------------


def test_the_field_is_not_named_like_mertons_structural_quantity() -> None:
    """`implied_pd_tail` is risk-neutral; Merton's `default_probability` is structural.

    Conflating them would let a consumer treat a risk-premium-inclusive probability as a physical
    default frequency -- the mistake this assertion exists to prevent.
    """
    fields = OptionsSignalResult.__dataclass_fields__
    assert "implied_pd_tail" in fields
    assert "default_probability" not in fields


def test_the_result_exposes_the_fields_and_defaults_to_none() -> None:
    r = OptionsSignalResult()
    assert r.implied_pd_tail is None
    assert r.implied_pd_n_strikes == 0
    profile = r.to_profile_dict()
    assert "implied_pd_tail" in profile
    assert "implied_pd_strike" in profile
    assert "implied_pd_n_strikes" in profile


def test_the_known_value_survives_the_profile_round_trip() -> None:
    r = OptionsSignalResult()
    r.implied_pd_tail = 0.076667
    r.implied_pd_strike = 70.0
    r.implied_pd_n_strikes = 3
    profile = r.to_profile_dict()
    assert profile["implied_pd_tail"] == pytest.approx(0.076667)
    assert profile["implied_pd_strike"] == 70.0
    assert profile["implied_pd_n_strikes"] == 3
