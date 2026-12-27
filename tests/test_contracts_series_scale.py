"""R391: hundred-and-fifty-ninth and hundred-and-sixtieth contracts -- `forecasting.SeriesScale.of`
(the per-variable centre and spread, with its spread floor) and `SeriesScale.invert` (the
inverse map -- the half of the pair the docstring says is answerable "by construction").

The class docstring is unusually explicit about why it exists: "A frozen dataclass rather
than two parallel dicts, so `'did we invert with the same scale we normalised with?'` is
answerable by construction." `of` documents that "centre and spread come from the same
window so a later call cannot accidentally mix a centre from one period with a spread from
another", and `MIN_SCALE` documents the reason for its floor: "A constant segment has std
0, and dividing by it produces inf/nan".

Measured and pinned for `of`:

* **a normal series is `(mean, std)`** -- `[1,2,3,4]` gives centre 2.5, scale
  `np.std` = 1.11803..., *not* pandas' ddof-1 1.29099 (a ddof-1 body returns a plausible
  spread that is 15% too wide and would silently mis-scale every pooled feature);
* **the floor actually fires**: a constant `[5,5,5]` has std 0 and gives scale **5.0**
  (`abs(center)`), and a constant zero `[0,0]` gives the `1.0` branch;
* **`scale` is always finite and `>= MIN_SCALE`** -- including an all-NaN array, an empty
  array (both -> `(0.0, 1.0)`) and a constant negative segment (`abs(center)`, not the
  negative centre);
* **non-finite inputs are excluded before the statistics** -- `[1, nan, 3, inf]` gives
  centre 2.0, scale 1.0, so one `inf` cannot poison the spread;
* the centre is finite and a float.

**The discriminating case is the floor.** A body that returns the raw `np.std` passes the
mean series and returns **0.0** for a constant segment, which is exactly the division the
docstring's `MIN_SCALE` comment exists to prevent: `normalise` would then produce
`inf`/`nan` for every value in that window and the pooled model would train on it. The
clause's `scale >= MIN_SCALE` postcondition refuses it.

**For `invert`:** the body is `center + scale * normalised`, i.e. the exact inverse of
`normalise`'s `(x - center) / scale`. Pinned: `invert(0.0) == center`, `invert` returns a
plain `float`, and the **round trip restores the input** -- normalise then invert is the
identity on a finite series. **The discriminating case is the sign/order of the two
operations:** a body returning `(normalised - center) / scale` (i.e. `normalise` again)
returns a float of the right type and would return a normalised value where original units
were promised. **Deliberately NOT pinned:** `invert` accepts only a scalar (`float(normalised)`
raises on a 1-d array -- `invert` of the whole `normalise` vector is a `TypeError`, measured,
and is the documented scalar signature, not a contract violation).

NOT pinned here: `normalise` itself (it is the forward half and is exercised through the
round trip), `_fit_global_lightgbm` and the pooling callers that use the scale.
"""

from __future__ import annotations

import numbers

import numpy as np

from operator1.contracts import Contract, ContractViolation
from operator1.models.forecasting import SeriesScale

_NORMAL = np.array([1.0, 2.0, 3.0, 4.0])
_CONSTANT = np.array([5.0, 5.0, 5.0])
_ZEROS = np.array([0.0, 0.0])
_ALLNAN = np.array([np.nan, np.nan])
_EMPTY = np.array([], dtype=float)
_MIXED = np.array([1.0, np.nan, 3.0, np.inf])
_NEGATIVE_CONSTANT = np.array([-5.0, -5.0])


def _ensures_of(args, _kwargs, result) -> bool:
    (values,) = args
    if not isinstance(result, SeriesScale):
        return False
    if not isinstance(result.scale, float) or not np.isfinite(result.scale):
        return False
    if not isinstance(result.center, float) or not np.isfinite(result.center):
        return False
    # THE RULE: the spread is floored at MIN_SCALE so normalise cannot divide by zero
    if result.scale < SeriesScale.MIN_SCALE:
        return False
    finite = values[np.isfinite(values)]
    # THE RULE: no finite value is the neutral scale
    if finite.size == 0:
        return result.center == 0.0 and result.scale == 1.0
    # THE RULE: the centre is the mean of the FINITE values
    expected_center = float(np.mean(finite))
    if result.center != expected_center:
        return False
    # THE RULE: the spread is np.std (ddof 0) of the finite values, floored
    std = float(np.std(finite))
    if np.isfinite(std) and std >= SeriesScale.MIN_SCALE:
        return result.scale == std
    expected_floor = 1.0 if abs(expected_center) < SeriesScale.MIN_SCALE else abs(expected_center)
    return result.scale == expected_floor


_OF_CASES = (
    (_NORMAL,),
    (_CONSTANT,),
    (_ZEROS,),
    (_ALLNAN,),
    (_EMPTY,),
    (_MIXED,),
    (_NEGATIVE_CONSTANT,),
)

OF_CONTRACT = Contract(name="SeriesScale.of", requires=None, ensures=_ensures_of, cases=_OF_CASES)


def _ensures_invert(scale: SeriesScale):
    """The clause for a BOUND method: `Contract.check` calls `fn(*args)`, so the only
    arguments a case can carry are the method's own -- hence one clause per scale."""

    def ensures(args, _kwargs, result) -> bool:
        (normalised,) = args
        if not isinstance(result, float):
            return False
        if not np.isfinite(result):
            return False
        # THE RULE: invert is center + scale * normalised, the exact inverse of normalise
        return result == scale.center + scale.scale * float(normalised)

    return ensures


_INVERT_SCALARS = ((0.0,), (1.0,), (-1.5,), (2.0,))


def invert_contract(scale: SeriesScale) -> Contract:
    """One contract per scale: a factory so the clause sees the scale it was built with."""
    return Contract(
        name="SeriesScale.invert",
        requires=None,
        ensures=_ensures_invert(scale),
        cases=_INVERT_SCALARS,
    )


def test_the_of_contract_holds():
    assert OF_CONTRACT.check(SeriesScale.of) == len(_OF_CASES)


def test_the_invert_contract_holds():
    assert invert_contract(SeriesScale.of(_NORMAL)).check(SeriesScale.of(_NORMAL).invert) == len(
        _INVERT_SCALARS
    )
    constant = SeriesScale.of(_CONSTANT)
    assert invert_contract(constant).check(constant.invert) == len(_INVERT_SCALARS)


def test_a_normal_series_is_centred_on_its_mean_and_scaled_by_np_std():
    """ddof 0, not pandas' ddof 1 -- the 15% spread difference matters."""
    scale = SeriesScale.of(_NORMAL)
    assert scale.center == 2.5
    assert scale.scale == float(np.std(_NORMAL))
    assert scale.scale != float(np.std(_NORMAL, ddof=1))


def test_the_floor_fires_on_a_constant_segment():
    """The discriminating rule: std 0 must become a usable denominator."""
    scale = SeriesScale.of(_CONSTANT)
    assert scale.center == 5.0
    assert scale.scale == 5.0, "abs(center), not std 0 and not 1.0"
    assert SeriesScale.of(_ZEROS).scale == 1.0
    assert SeriesScale.of(_NEGATIVE_CONSTANT).scale == 5.0, "abs(center), not the negative centre"


def test_non_finite_inputs_are_excluded_before_the_statistics():
    scale = SeriesScale.of(_MIXED)
    assert scale.center == 2.0, "mean of [1, 3], not of [1, nan, 3, inf]"
    assert scale.scale == 1.0
    assert SeriesScale.of(_ALLNAN) == SeriesScale(center=0.0, scale=1.0)
    assert SeriesScale.of(_EMPTY) == SeriesScale(center=0.0, scale=1.0)


def test_the_scale_never_goes_below_min_scale():
    for values in (_NORMAL, _CONSTANT, _ZEROS, _ALLNAN, _EMPTY, _MIXED, _NEGATIVE_CONSTANT):
        scale = SeriesScale.of(values)
        assert scale.scale >= SeriesScale.MIN_SCALE, values
        assert np.isfinite(scale.scale)


def test_normalise_then_invert_restores_the_series():
    scale = SeriesScale.of(_NORMAL)
    normalised = scale.normalise(_NORMAL)
    assert float(normalised.mean()) == 0.0
    assert abs(float(normalised.std()) - 1.0) < 1e-12
    restored = [scale.invert(value) for value in normalised]
    assert np.allclose(restored, _NORMAL)
    assert scale.invert(0.0) == scale.center
    assert scale.normalise(np.array([scale.center]))[0] == 0.0


def test_the_of_contract_refuses_a_body_without_the_floor():
    def no_floor(values: np.ndarray) -> SeriesScale:
        """The pre-contract shortcut: the raw np.std, so a constant segment divides by 0."""
        finite = values[np.isfinite(values)]
        if finite.size == 0:
            return SeriesScale(center=0.0, scale=1.0)
        return SeriesScale(center=float(np.mean(finite)), scale=float(np.std(finite)))

    degenerate = no_floor(_CONSTANT)
    assert degenerate.scale == 0.0, "a constant window really does produce a 0 spread"
    # the poisoning is the POINT of this control, so the divide-by-zero warning is expected
    with np.errstate(divide="ignore", invalid="ignore"):
        poisoned = degenerate.normalise(_CONSTANT)
    assert not np.isfinite(poisoned).all(), "the zero spread really does poison the normalised row"
    try:
        OF_CONTRACT.check(no_floor)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the unfloored spread.
        pass
    else:
        raise AssertionError("the clause accepted a zero spread")


def test_the_invert_contract_refuses_a_body_that_normalises_again():
    def wrong_direction(scale: SeriesScale, normalised: float) -> float:
        """The broken shape: the forward transform returned where the inverse was promised."""
        return (float(normalised) - scale.center) / scale.scale

    real = SeriesScale.of(_NORMAL)
    assert wrong_direction(real, 1.0) != real.invert(1.0), "the two directions really differ"
    assert isinstance(wrong_direction(real, 1.0), numbers.Real)
    try:
        invert_contract(real).check(wrong_direction)
    except ContractViolation:
        # INTENTIONAL: the clause must refuse the forward transform as an inverse.
        pass
    else:
        raise AssertionError("the clause accepted the forward transform as invert")
