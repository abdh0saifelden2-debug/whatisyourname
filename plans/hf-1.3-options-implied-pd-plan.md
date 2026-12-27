# Wire HF method 1.3 — Options-Implied Default Probability (Carr & Wu 2011)

**Status:** plan (research + comparison + listing + ripple). **Not yet implemented.**
**Rule basis:** standing rules 6–8 require, in this order, donor research at source, a
side-by-side donor-vs-ours comparison, a listing, and a plan — before any code moves.
**Trigger:** `plans/hf-analysis-full-implementation-plan.md` method 1.3, the last of the two
unimplemented HF methods (R43).

## PART 0 — Research, read at source

`py_vollib` is the donor (MIT), and its shape is a two-layer split:

| donor file (fetched from the repository) | what it does |
|---|---|
| `vollib/black_scholes/__init__.py` (`black_scholes(flag, S, K, t, r, sigma)`) | undiscounts: `F = S / exp(-r·t)`, prices, then re-discounts: `undiscounted_black(F, K, σ, t, flag) * exp(-r·t)` |
| `vollib/black/__init__.py` (`undiscounted_black`) | delegates the numerical core to `lets_be_rational.black` (Jäckel's rational approximation) |
| `vollib/black_scholes/implied_volatility.py` | inverts price→σ via `lets_be_rational.implied_volatility_from_a_transformed_rational_guess`, after `price / exp(-r·t)`; raises `PriceIsAboveMaximum` / `PriceIsBelowIntrinsic` when the price is outside the no-arbitrage range |

**The donor's two ideas worth porting, neither of which needs its dependency:**
1. **Price→σ is an inversion, not a fit.** The input is the observed option price; σ is recovered.
2. **Range-reject before inverting.** A price outside `[intrinsic, max]` is not a σ problem; it is
   bad data, and the donor says so explicitly rather than returning a number.

**Academic basis (the method, not the donor):** Carr & Wu (2011, *RFS*), "A Simple Robust Link
Between American Puts and Credit Protection". The economic claim: deep-OTM put prices embed a
risk-neutral probability of a large drop, so they carry information about default that a
Merton structural model (already implemented as `_compute_merton_term_structure`) cannot see,
because Merton reads the equity surface while puts read the *option* surface.

## PART 1 — Comparison, donor vs ours as it stands immediately before the edit

| axis | donor (`py_vollib`) | ours today | difference | class |
|---|---|---|---|---|
| σ from price | `implied_volatility_from_a_transformed_rational_guess` (Jäckel, exact to machine precision) | `_bs_delta_call` computes δ from a **given** σ; the chain's `impliedVolatility` column is used as-is | we never invert; we consume the vendor's σ | deliberate — the vendor already solves it, and Jäckel's routine is LGPL-adjacent and not vendored |
| price→PD link | out of scope for the donor (it is an options-pricing library, not a credit model) | `_compute_merton_term_structure` gives a **structural** PD from equity (`distance_to_default`, `default_probability`) | the two PDs read different surfaces | **the gap this plan fills** |
| the put surface | n/a | `compute_options_signals` loads `chain.puts` **raw** (no column slicing) — `strike`, `lastPrice`, `impliedVolatility`, `openInterest` all live | the data IS present where the compute happens | opportunity, not a blocker |
| what is persisted | n/a | `OptionsSignalResult` keeps 7 aggregates; `to_profile_dict()` exposes no price or strike | the raw surface is discarded **after** the function returns | the reason R43 first mis-stated this as only an argument-threading problem |

**Conclusion from the comparison.** The plan's own instruction ("New function in
`advanced_methods.py`") is the wrong shape: by the time `run_advanced_methods` runs, the put
surface is gone. The port must happen **where the chain is still live** —
`compute_options_signals`, which already has `puts_df`, `spot` and `T` in scope — and the result
must then be *persisted* so the advanced-method layer can read it.

## PART 2 — The port (structure, per the donor's two ideas)

A deep-OTM put earns money only if the underlying falls below its strike, so its price bounds the
risk-neutral probability of that fall. With `P(K)` the observed put price, `K` the strike and
`D = exp(-r·T)` the discount factor:

```
max_loss_per_contract = K·D − P(K)          # what you can gain by the fall
p_below_K             = P(K) / (K·D)        # price as a share of the discounted strike
```

`p_below_K` is the market-implied probability of finishing below `K` (a put's payoff is at most
the discounted strike, so its price cannot exceed it). Averaging over the deepest OTM strikes
whose open interest is non-trivial gives a **single** risk-neutral tail probability, which is the
quantity Carr & Wu relate to credit risk. The donor's contribution is the discipline around it:
**reject** any strike whose observed price lies outside `[0, K·D]` rather than letting one bad
quote move the average.

Deliberately NOT ported: Jäckel's rational σ inversion (we use the vendor's `impliedVolatility`,
which is already present), and any LGD estimate beyond a documented constant — Carr & Wu's LGD
link needs a credit-spread input we do not have, so the plan emits the PD and says plainly that
LGD is an assumption, not a measurement.

## PART 3 — Listing: every file and the exact change

| file | change |
|---|---|
| `operator1/features/options_signals.py` | new `_compute_implied_default_probability(puts_df, spot, T)` returning `dict`; extend `OptionsSignalResult` with `implied_pd_tail`, `implied_pd_strike`, `implied_pd_n_strikes` (all optional); add a `# 7.` block to `compute_options_signals` that calls it and injects `options_implied_pd_tail` into `cache`; expose the three fields in `to_profile_dict()` |
| `config/hedge_fund_weights.yml` | **not required** — the method has no tunable weight; the OTM threshold is a documented constant |
| `plans/hf-analysis-full-implementation-plan.md` | mark 1.3 implemented, citing the real site |

**Not changed:** `advanced_methods.py` (wrong layer, per PART 1), `OptionsInputs` (the chain is
already carried raw), the six existing signals, and `_bs_delta_call`.

## PART 4 — Ripple analysis

1. **Does it change any existing number?** No. It adds fields and one cache column; nothing reads
   them yet, so no published figure moves. The report reader is a *separate* change (the R38
   lesson: a computed value with no reader is the F08 defect).
2. **Does it need network?** No — it is a pure function of `(puts_df, spot, T)`, all already
   in scope, so it is testable with a synthetic chain and needs no yfinance.
3. **Can it break the step?** Only if it raises. Every division is guarded
   (`K·D > 0`, `n_strikes > 0`), and one bad strike is skipped rather than fatal, mirroring the
   donor's explicit rejection.
4. **Does `r` (risk-free rate) matter?** It is a documented constant (0.05, matching
   `_bs_delta_call`'s default), not a fitted parameter. Recorded, because it is an assumption.
5. **Is the field read?** It must be, or this is the F08 defect again. The reader is added in the
   same change for the cache column; the report reader is listed as follow-up work in PART 3's
   note rather than silently omitted.
6. **Does R38's guard see it?** The new `OptionsSignalResult` fields are dataclass fields, so the
   dead-field guard will flag them as write-only unless a reader exists — a deliberate forcing
   function, and the reason item 5 is mandatory rather than optional.
7. **Does it duplicate Merton?** No, and the two are complementary: Merton reads equity
   (structural), this reads the put surface (risk-neutral). Both are recorded separately in
   `model_used`-style naming so a consumer can tell which one produced a number.

Iteration 2 found items 5, 6 and 7; iteration 3 found nothing new.

## PART 5 — Verification plan

* A synthetic chain with a **known**-answer construction (a put priced off a fixed σ) must return
  the corresponding tail probability within tolerance.
* An out-of-range price must be **skipped**, not averaged in — the donor's explicit rejection.
* An empty chain, a chain with one strike, and `T = 0` must each return `None` rather than raise.
* The cache column must appear when the input is present and be absent otherwise.
* Each test must be proven to fail against a deliberately broken implementation.

## PART 6 — What will NOT be claimed

* Not a calibrated PD: it is a *risk-neutral* tail probability, which includes a risk premium and
  is not a physical default frequency. The docstring and the field name say `implied_pd_tail`, not
  `default_probability`, so it cannot be mistaken for Merton's output.
* Not LGD-verified: the LGD link in Carr & Wu needs credit spreads we do not carry.
* Not a new dependency: the port uses `norm.cdf`, already imported **locally inside**
  `_bs_delta_call` (`options_signals.py:110`), not at module scope — the new helper imports it the
  same way rather than adding a module-level import (measured before implementing, so this plan
  describes the file as it actually is).
