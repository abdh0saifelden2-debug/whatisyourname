# Triage: M13–M25 measured one at a time, before treating any

*2026-12-13. Executed as `tests/test_model_triage.py`. Rules 6 + 8, plus the
`python-experiment-audit` skill's "one test at a time" and rule 5 ("data-dependent
claims need data; if the input is unavailable the verdict is UNVERIFIABLE, not PASS").*

## Why triage before treatment

Half the ledger's entries so far dissolved under measurement (M4, M9, M12), and my own
error rate was comparable to the code's (10 retracted sub-claims across M9–M13). Running
13 full research→comparison→plan→implement cycles to discover most models are fine would
be the wrong order. This file answers **"does it do its stated job"** for each model, so
only the ones that fail get the full procedure.

## Part 1 — Nine of my first ten tests were MY errors

The first version failed **10 of 10**. Nine were my import/argument/field mistakes, not
model defects — the same false-positive pattern that manufactured a non-existent bug in
M12. Recorded because it is the recurring failure of this whole exercise:

| My error | Reality |
|---|---|
| `from copula import fit_copula` | the function is `run_copula_analysis(cache, variables)` |
| `from regime_detector import detect_regimes` | it is `detect_regimes_and_breaks(cache)` |
| `from models.survival import ...` | **no `survival` module exists** |
| `run_genetic_optimization(n_features=, objective=)` | it takes `(cache, forecast_result, population_size=...)` |
| `find_historical_analogs(query_start=)` | it is `query_window=` |
| `float(res.copula_correlation)` | it is a **nested dict** (a correlation matrix) |
| `bar.open` over a list | `next_day` is a single `OHLCCandle` |
| `a.start_index` | the field is **`start_idx`** |
| `build_entity_graph("SELF", {"SELF": [{ticker:...}]})` | entities need `isin` + `name`; the dict is keyed by group |
| Cox sign `< 0` | the fixture's parameterisation implies **`> 0`** |

Two of these *manufactured* failures worth naming, because I nearly filed them as defects:
- `getattr(a, "start_index", -999)` returned the default for **every** analog, producing
  "planted duplicate at 120 not among [-999, -999, ...]". A field-name typo, reported by the
  test as a DTW failure.
- Passing columns named `a`/`b` gave "Need >= 2 variables for copula" — the model was right;
  my column names were not in its candidate list.

## Part 2 — Two skips were hiding real preconditions, not passing

Per the audit skill, a skip is not a pass. Both turned out to be **correct model
preconditions** I had violated, and satisfying them exposed two of the failures above:
- copula requires ≥ 2 *named* variables (auto-selection is from a fixed candidate list);
- DTW requires ≥ 2 variables ("Fewer than 2 DTW variables available") because the distance is
  over a multi-variable, per-variable-normalised feature vector.

## Part 3 — Result: 10/10 pass, 0 skip

| Model | Property asserted | Verdict |
|---|---|---|
| M13 Copula | correlated pair's dependence (0.945) ≫ independent pair's | **works** |
| M14 Regime | 2 distinct HMM regimes recovered from a planted 10x vol swing | **works** (with a real defect, below) |
| M15 Sensitivity | the dominant input is ranked first by first-order Sobol | **works** |
| M16 Feature select | signal kept, ≥ 1 of 3 noise features dropped | **works** |
| M17 DTW | planted duplicate ranked among the top-k analogs | **works** |
| M18 Cycle | planted 21-period sine recovered | **works** |
| M19 Genetic opt | weights returned, sum to 1, fitness history non-trivial | **works** |
| M20 OHLC | bars coherent (`low ≤ min(o,c) ≤ max(o,c) ≤ high`) | **works** |
| M21 Survival | `lifelines` Cox recovers the planted coefficient (+0.532 vs +0.5) | **works** |
| M23 Graph risk | non-empty graph + finite risk metrics | **works** |

## Part 4 — The one real defect triage found: M14

`detect_regimes_and_breaks` **silently disables the HMM when `volatility_21d` is absent**:

```
cache WITH volatility_21d     -> regime_hmm has 2 distinct values
cache WITHOUT volatility_21d  -> regime_hmm has 0 distinct values
    message: "Insufficient observations for HMM (0 < 60) -- skipping"
```

Mechanism (`regime_detector.py:685`): when the column is missing, `volatility` becomes
`np.full(n, nan)`; the conjunction mask `~isnan(X).any(axis=1)` then eliminates **every**
row, and the guard reports *insufficient observations* when 400 valid returns were present.

So one absent optional column disables the regime detector entirely, and the message
misdiagnoses the cause as a data shortage. **This is the M14 item that gets the full
procedure** — with `hmmlearn` present as the donor.

## Part 5 — Not doing
- Not treating the nine passing models: they do their job.
- Not replacing any of them: per instruction, a replacement is warranted when a model fails
  its purpose *after* being genuinely fixed — none of these do.
