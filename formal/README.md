# Formal verification (Lean 4)

Machine-checked proofs of the interval invariants that
`operator1/models/prediction_aggregator.py` depends on, and that
`tests/test_interval_invariants.py` currently checks by sampling.

The difference is the point: the Python tests exercise *particular inputs* and
can only catch a bug those inputs happen to hit. The theorems in
`Interval.lean` hold for **every** input, and Lean refuses to accept them
otherwise.

## Run it

```bash
formal/verify.sh          # or: lean formal/Interval.lean
```

Exit code 0 means every theorem checked. If Lean is not installed the script
prints how to install it and exits 0, so it never breaks a machine that does not
have the toolchain.

Toolchain: Lean 4.36 (via elan). `Interval.lean` is written against **core**
Lean only — no Mathlib — because Mathlib is a multi-GB dependency and the
properties below do not need it.

## What is proved

| Theorem | Meaning |
|---|---|
| `point_within_bounds` | `lower ≤ point ≤ upper` for any non-negative spread |
| `lower_le_upper` | the interval is never inverted |
| `width_scale` | the interval width is linear in the input scale |
| `upper_mono`, `lower_antitone` | a wider spread widens the band |
| `survival_never_narrows` | falling survival probability never narrows the band |
| `capSpread_eq_self` | within the cap, capping is the identity |
| `capSpread_le` | the cap is a genuine ceiling |
| `capSpread_mono` | capping never reports a wider interval as narrower |
| `capped_point_within_bounds` | bounds survive capping |
| `old_cap_erases_widening` | **the old `abs_cap` provably erased widening** |

### The negative control

`old_cap_erases_widening` is the reason this file exists. The original bug
clamped every interval to `point ± 0.5·|point|`, so two *different* spreads
produced the *identical* reported width — the widening phases were silently
discarded, and `hw/|point|` sat at exactly 0.500000 at every horizon.

The theorem proves that collapse for every point value and every spread above
the cap, rather than asserting it about one example. Paired with
`capSpread_eq_self` (the fixed rule is the identity inside the cap) and
`capSpread_mono` (it never inverts order), this establishes that the
replacement is **correct**, not merely different.

## What is deliberately NOT proved

Stated so the boundary is not mistaken for completeness:

1. **Square root and float arithmetic.** `compute_uncertainty_bands` uses
   `math.sqrt(horizon_days)`, `float` RMSE, and `math.sqrt(within² + between²)`.
   These enter the model as *inputs satisfying monotonicity hypotheses*, not as
   re-proved facts. Proving them would need Mathlib's real-analysis library.

2. **The confidence level ↔ z-score mapping.** `Z_SCORE_90 = 1.645` is taken as
   given. A real-valued treatment would need the normal CDF.

3. **The cap's numeric value.** The theorems say a cap which is a ceiling and
   which does not bind is safe. They do **not** say `cap_sigma_multiple = 6.0`
   is the right number; that is a calibration question, and it is answerable
   only from scored predictions (see `prediction_ledger`).

4. **Conformal coverage.** Nothing here proves the intervals achieve their
   nominal coverage. That is the exchangeability problem discussed in
   `plans/github-research-confidence-band-uncertainty-methods-implementation-
   findings.md` §F1–F2, and it requires data, not proof.

So: the *algebra* of the interval construction is now verified. Its
*calibration* remains empirical.

## Relationship to the evaluation charts

This directory proves the interval **algebra**: that `lower <= point <= upper`,
that width scales, that the cap never distorts an honest interval, and that the
old `abs_cap` provably erased widening.

`operator1/monitoring/evaluation_charts.py` measures the interval **calibration**:
whether real outcomes land inside the published bands at the rate they claim.

The two are complementary, and `abs_cap` is the case that shows why both are
needed. Lean proves the old rule was wrong for every input; the calibration
plane makes it visible in one glance (a vertical stack of horizons at one width,
with coverage pinned at nominal -- which is exactly why coverage alone could not
have caught it). `tests/test_evaluation_charts.py::
test_collapsed_widths_stack_vertically` pins that the chart can see it.

Neither substitutes for the other. A proof cannot tell you the inputs were
sensible; a chart cannot tell you a property holds for every input.
