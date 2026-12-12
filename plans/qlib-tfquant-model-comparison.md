# Which of Qlib's and tf-quant-finance's models overlap ours, and what to copy

*2026-12-10. Read at source: `microsoft/qlib` `qlib/contrib/model/` and
`google/tf-quant-finance` `tf_quant_finance/models/`.*

## The honest overlap table

Read from our own registry (`grep '^def fit_' operator1/models/forecasting.py`)
against Qlib's model zoo.

| Model | Ours | Qlib | Same model? | Verdict |
|---|---|---|---|---|
| LSTM | `fit_lstm`, `fit_batched_lstm` | `pytorch_lstm.py` | **Yes** | **Copied their early-stopping structure — found 3 real bugs** |
| Transformer | `fit_transformer`, `transformer_forecaster.py` | `pytorch_transformer.py` | **Yes** | Same fix applied |
| GBDT / tree ensemble | `fit_tree_ensemble` | `gbdt.py`, `xgboost.py`, `catboost_model.py` | Essentially | Nothing to take; theirs is a thin wrapper over the same libraries |
| Linear | `fit_baseline` | `linear.py` | Yes | Nothing to take |
| Dynamic factor | `fit_dynamic_factor` | — | — | Ours only |
| Kalman / GARCH / VAR / ETS | all four | — | — | Ours only; Qlib has no classical time-series models |
| Particle filter | `fit_particle_filter` | — | — | Ours only |

So the overlap is **narrower than it looks**: four families, and for two of them
(GBDT, linear) their implementation is a wrapper with nothing to learn. The
genuine value came from the LSTM/Transformer comparison, and it was not a feature
— it was a **defect in our code** (see the early-stopping work).

### What they have that we do not, and whether it fits

| Qlib model | What it does | Fits our problem? |
|---|---|---|
| **TRA** (`pytorch_tra.py`) | Temporal Routing Adaptor: a router that looks at *historical prediction errors* and routes each sample to one of N predictors, trained with Gumbel-softmax so the assignment is learned. Explicitly designed for **regime change**. | **Yes — this is the one worth considering.** Our `regime_mixer.soft_regime_predict` blends per-regime predictions by `P(regime)`, but the probabilities come from HMM/GMM, not from a learned router watching its own error. |
| ALSTM | LSTM with temporal attention | Marginal; our LSTM is one of several forecasters behind a cascade, not the primary model |
| GATs | Graph attention over stocks | No — we analyse one company, not a cross-section |
| TCN / Localformer / IGMTF / HIST | Architecture variants | No — same reason: these exist to win IC benchmarks on 300-stock panels |
| DoubleEnsemble | Sample reweighting + feature selection across sub-models | **Partially.** Their "sample reweighting by loss" idea resembles our `compute_regime_training_weights`; theirs is per-sample, ours is per-regime |
| TabNet / SFM / KRNN / ADARNN / ADD | — | No |
| `highfreq_gdbt_model` | GBDT tuned for high-frequency labels | No |

### The TRA idea, stated precisely

From `TRA.forward(hidden, hist_loss)`:

1. `predictors` is a linear map from the backbone hidden state to `num_states`
   predictions — one per latent state.
2. A `router` (a small RNN over **historical losses**, not over features) produces
   a state assignment.
3. `F.gumbel_softmax(..., hard=True)` makes the assignment discrete in the
   forward pass but differentiable in the backward pass.
4. Loss = task loss + `lamb * sum(prob * log(prob))`-style regularisation that
   teaches the router which state to assign.

The transferable insight is **the router is trained on its own past error**. Our
regime blending uses exogenous regime probabilities; theirs learns "which
predictor has been working lately" from the residuals. Those are different
signals and ours is blind to the second.

### Why it is not implemented here

Three reasons, in order of weight:

1. **It needs a learned backbone to sit on.** TRA routes *hidden states* from an
   RNN/Transformer. Our forecasting is a cascade that tries Kalman → VAR → LSTM →
   tree → ETS and keeps the first that fits; there is often no NN backbone
   running at all. Bolting TRA onto a hand-picked ETS baseline is not the same
   model.
2. **It needs many samples per regime.** `num_states` predictors each need enough
   data to train. Our caches are 2 years of daily rows for one company — the
   regime detector already struggles to get 10 observations per regime
   (`_MIN_OBS_PER_REGIME`).
3. **It is a modelling addition, not a fix.** Per the standing rule in this repo,
   modelling changes get their own before/after measurement rather than being
   slipped in with cleanup.

Recorded here so it is a considered decision rather than an oversight.

## tf-quant-finance: models

| Their module | What it does | Ours | Verdict |
|---|---|---|---|
| `models/` (euler, milstein, heston, sabr, hull_white, cir, hjm) | SDE **pricing** of derivatives | — | We do not price options. No overlap. |
| `realized_volatility.py` | RV from paths, with an explicit `PathScale` enum | `_compute_realized_vol_decomposition` | Formula already matches (we use Barndorff-Nielsen bipower correctly). **One idea worth noting:** their `PathScale.ORIGINAL/LOG` enum forces the caller to *declare* whether input is log or raw — a class-of-bug guard we do not have. |
| `longstaff_schwartz/` | Least-squares Monte Carlo for early-exercise | — | Our MC is path-*simulation*, not optimal-stopping. No overlap. |
| `models/valuation_method.py` | `ANALYTIC / MONTE_CARLO / FINITE_DIFFERENCE` enum | `ResampledCache.data_source` | Same spirit; ours already records provenance. |

The tf-quant value was structural, already taken and measured: the draws seam,
the prefix-sum-as-matrix-product, and the sampling/valuation split. See
`plans/monte-carlo-industry-methods-adoption-plan.md`.

## Bottom line

- **LSTM and Transformer are the same models we run, and comparing them found
  three real defects** — that is the highest-value outcome of this research, and
  it is a bug fix rather than a feature.
- **TRA is the one model worth adopting later**, and only if the pipeline ever
  gains a sustained NN backbone; it is specified above with its preconditions.
- Everything else in their model zoos solves cross-sectional stock ranking or
  derivative pricing, neither of which this pipeline does.
