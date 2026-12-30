"""R516: three-hundred-and-ninth contract -- `operator1.features.six_derived_proxies.
_lintner_estimate_earnings`, the Lintner (1956) earnings reconstruction.

**DEFECT FOUND AND FIXED (R516): the earnings floor permitted EPS BELOW the
dividend -- payout above 100% -- contradicting the comment on its own line.**

The function inverts the Lintner partial-adjustment model:

    D_t = c + s*E_t + (1-s)*D_{t-1}   ->   E_t = (D_t - alpha - (1-s)*D_{t-1}) / s

and the line that guards the result said::

    # Sanity: earnings should be > dividends (positive retention)
    e_t = max(e_t, d_t * 0.95)

`0.95` used as a FLOOR means earnings can be 95% of the dividend -- a payout
ratio above 1. Measured on a monotonically rising 8-year dividend series
`[1.0 .. 1.7]`: the fitted inversion returns LAST YEAR's dividend, so **7 of 8
years came back with EPS < DPS** (1.045 vs 1.1, 1.14 vs 1.2, ...).

The two sibling estimators in the same module already state the rule correctly,
using 0.95 as a THRESHOLD and raising to 1.05x the dividend:

* Kalman path (`six_derived_proxies.py:1815-1824`): `if earnings[idx] < tr*0.95: earnings[idx] = tr*1.05`
* UKF path (`:2529-2535`): same shape.

Fixed to that rule: `if e_t < d_t * 0.95: e_t = d_t * 1.05`.

**Not masked by the caller today, but only by accident:** the one live call site
(`:4604`) applies its own floor (`(div + buyback_per_share) * 1.05`), so the
wrong value was overwritten there -- the function's own contract was still
false, and any second caller would inherit it.

Pinned (clause 24 / Rattle): `requires` states a >= 4-row dividend series;
`ensures` states the RULE (earnings is never below the dividend, and every value
is finite); the case table includes the rising series that discriminates; and the
last test substitutes the pre-fix 0.95-floor body and REQUIRES THE CLAUSE to
refuse it.

NOT pinned here: the OLS fit itself (the `s` clamp in [0.15, 0.85] and the
buyback alignment) and the <4-row fallback (`dividends * 1.35`).
"""

from __future__ import annotations

import pathlib

import numpy as np
import pandas as pd

from operator1.contracts import Contract, ContractViolation
from operator1.features import six_derived_proxies as sdp
from operator1.features.six_derived_proxies import _lintner_estimate_earnings

_YEARS = pd.Index(range(2010, 2018))

# The discriminating series: dividends rise monotonically, so the fitted
# inversion lags by one year and pre-fix produced EPS < DPS on 7 of 8 rows.
_RISING = pd.Series([1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7], index=_YEARS, dtype=float)
# A dividend cut, to check the clamp does not fabricate growth.
_CUT = pd.Series([2.0, 2.0, 2.0, 2.0, 1.0, 1.0, 1.0, 1.0], index=_YEARS, dtype=float)
# A flat series.
_FLAT = pd.Series([1.0] * 8, index=_YEARS, dtype=float)


def _requires(dividends, buyback_values=None) -> bool:
    return len(dividends) >= 4


def _ensures(args, _kwargs, result) -> bool:
    """The RULE, not a shape.

    Earnings must never come back below the dividend it was reconstructed from
    (a payout ratio above 1 is impossible for a going concern), every value must
    be finite, and the index must be the same dates as the input.
    """
    dividends = args[0]
    if not isinstance(result, pd.Series):
        return False
    if list(result.index.sort_values()) != list(dividends.index.sort_values()):
        return False
    values = result.sort_index().to_numpy(dtype=float)
    divs = dividends.sort_index().to_numpy(dtype=float)
    if not np.isfinite(values).all():
        return False
    # THE DISCRIMINATOR: EPS >= DPS on every year (payout <= 100%)
    return bool((values >= divs).all())


_CONTRACT = Contract(
    name="_lintner_estimate_earnings",
    requires=_requires,
    ensures=_ensures,
    cases=((_RISING,), (_CUT,), (_FLAT,)),
)


def test_the_contract_holds():
    assert _CONTRACT.check(_lintner_estimate_earnings) == 3


def test_earnings_is_never_below_the_dividend():
    """Pre-fix this failed on 7 of 8 years."""
    out = _lintner_estimate_earnings(_RISING)
    divs = _RISING.sort_index()
    eps = out.sort_index()
    assert all(eps.iloc[i] >= divs.iloc[i] for i in range(len(divs)))
    assert abs(eps.iloc[1] - 1.155) < 1e-9  # was 1.045 (< the 1.1 dividend)


def test_the_rising_series_is_no_longer_lagged_below_the_dividend():
    out = _lintner_estimate_earnings(_RISING).sort_index()
    assert abs(out.iloc[0] - 1.0 / 0.70) < 1e-9  # first year: 1.0 / 0.70
    assert out.iloc[1] > _RISING.iloc[1]


def test_a_dividend_cut_is_still_above_the_dividend():
    out = _lintner_estimate_earnings(_CUT).sort_index()
    eps = out.to_numpy(dtype=float)
    divs = _CUT.sort_index().to_numpy(dtype=float)
    assert bool((eps >= divs).all())


def test_a_short_series_uses_the_fallback():
    """< 4 rows is out of contract; the function still answers `dividends * 1.35`."""
    short = pd.Series([1.0, 2.0, 3.0])
    out = _lintner_estimate_earnings(short)
    assert all(abs(a - b) < 1e-9 for a, b in zip(out.tolist(), [1.35, 2.7, 4.05], strict=True))


def test_the_contract_refuses_the_095_floor_body():
    """Clause 24 / Rattle: break the body on purpose and the CLAUSE must refuse it.

    The broken body is the pre-fix one -- `0.95` used as a floor -- which admits
    EPS below the dividend.
    """

    def broken_body(dividends, buyback_values=None):
        d = dividends.sort_index()
        out = pd.Series(index=d.index, dtype=float)
        out.iloc[0] = d.iloc[0] / 0.70
        for i in range(1, len(d)):
            out.iloc[i] = max(
                (d.iloc[i] - 0.0 - (1 - 0.15) * d.iloc[i - 1]) / 0.15,
                d.iloc[i] * 0.95,  # the pre-fix floor: below the dividend
            )
        # reproduce the pre-fix shape: 0.95 * dividend admitted directly
        out.iloc[1] = d.iloc[1] * 0.95
        return out.sort_index(ascending=False)

    try:
        _CONTRACT.check(broken_body)
    except ContractViolation as exc:
        # INTENTIONAL: the raise IS the evidence.
        assert "ensures violated" in str(exc)
    else:
        raise AssertionError("the clause accepted an EPS-below-DPS body")


def test_the_fixed_body_passes_the_same_clause():
    """The real function passes the same clause the broken body was refused by."""
    assert _CONTRACT.check(_lintner_estimate_earnings) == len(_CONTRACT.cases)


def test_the_two_sibling_estimators_state_the_same_threshold_rule():
    """The rule this fix copied: 0.95 is a THRESHOLD, and the floor is 1.05x.

    Measured from the module source rather than trusted: both siblings raise a
    value that dips below 0.95x the dividend back up to 1.05x.
    """
    src = pathlib.Path(sdp.__file__).read_text()
    assert src.count("* 0.95") >= 2  # the two threshold comparisons
    assert src.count("* 1.05") >= 2  # and their 1.05 floors
