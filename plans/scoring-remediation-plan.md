# Remediation plan: news-sentiment and conflict-risk scoring

*2026-12-10. Full plan for the 14 items in
`plans/scoring-models-review-and-research-inventory.md`. Nothing here is
implemented yet.*

Written after reconnaissance of every consumer, every test that pins behaviour,
and every ripple path. Verified facts are marked **[V]** with how they were
checked; design choices are marked **[D]** with the reason.

---

## PART 0 — Verified starting state

### Consumers of `compute_news_sentiment` **[V]** — 3 production call sites

| Site | Passes | Reference date available? |
|---|---|---|
| `main.py:2413` | `llm_client`, `symbol`, `market_id`, `company_name` | `_backtest_end_date` in scope (set from `--end-date`) |
| `backtest_runner.py:1359` | same four | `state.end_date` in scope |
| `monitoring/model_tests.py:135` | same four | none (probe path) |

### Consumers of `assess_conflict_risk` **[V]** — 2 production + 1 probe

| Site | Call |
|---|---|
| `main.py:1371` | `assess_conflict_risk(cc, company_name)`, then `inject_conflict_risk_into_cache` |
| `main.py:2322` | `assess_linked_entity_conflict(...)`, then inject again |
| `monitoring/model_tests.py:114` | `assess_conflict_risk("US")` |

### Columns that actually reach the models **[V]**

`stage3_temporal.py:48-66` builds `state.extra_vars` from a **prefix allowlist**
that includes `"sentiment_"`, `"conflict_"` and `"policy_risk_"`. So anything
added under those prefixes becomes a model feature automatically — which is
why column additions and renames ripple further than they look.

### Columns produced **[V]**

news: `sentiment_score`, `sentiment_count`, `sentiment_momentum_5d`,
`sentiment_momentum_21d`, `sentiment_volatility_21d`, `is_missing_sentiment`,
`policy_risk_score`, `policy_risk_max`.
conflict: `country_conflict_flag`, `company_conflict_flag`,
`conflict_intensity_score`, `sanctions_flag`, `fragile_state_flag`,
`conflict_type`, plus 3 linked-entity columns.

### Test coverage **[V]**

| Module | Test file | Tests |
|---|---|---|
| `conflict_risk` | `tests/test_conflict_risk.py` | 24, incl. **5 that assert score ranges** |
| `news_sentiment` | **none** | 0 |
| `supplement` | `tests/test_supplement_and_translator.py` (translator only) | 0 for supplement |

The five score assertions are a hard constraint on the aggregation change, and
checking them first is what produced the design in Phase 2:

```
peaceful (all zeros)     score == 0.0
active war (all high)    0.7 < score <= 1.0
sanctioned only          0.0 < score < 0.3
fragile + events         0.2 < score < 0.7
extreme values           0.0 <= score <= 1.0
```

### Two pre-existing defects found while mapping **[V]**

**P1. `vanity.py:313` reads a column that is never produced.**
```python
sentiment = df.get("news_sentiment_score", pd.Series(np.nan, index=df.index))
```
Grepped every writer: the producer creates `sentiment_score`; `news_sentiment_score`
is created **nowhere**. So `_sentiment_reality_gap` always operates on an all-NaN
series, `has_data` is always False, and the vanity score for that dimension is
always NaN. The function is dead. This is exactly the class of silent
column-name drift the earlier work catalogued.

**P2. `_apply_time_varying_conflict` early-returns for sanctioned-only
countries.** **[V]**
```python
if not start_str or not conflict_result.country_conflict_flag:
    return cache
```
A sanctioned-only country scores ~0.05 intensity, so `country_conflict_flag` is
False (the threshold is >0.3), so the function returns immediately. Measured:
**8 of 13** sanctioned countries have no `CONFLICT_START_DATES` entry, so their
`sanctions_flag` is 1 for **every** day in the window, including days before the
sanctions existed. The comment says "keep sanctions and fragile state flags
unchanged (they may predate the war)" — a deliberate choice, but it means for
those 8 the flag carries no time information at all while being 5% of the score.

---

## PART 1 — Ripple analysis (done properly, per item)

The instruction was to keep re-thinking what each change touches. Here is the
ripple pass, then the re-think pass, then what changed as a result.

### First pass — naive

| Item | Touches |
|---|---|
| F1 `bfill` | `news_sentiment.py` aggregation |
| F8 tone | `_compute_intensity_score` signature |
| F7 aggregation | same function |
| F3 count | news injection |
| F6 normalisation | `_compute_policy_risk_score` |
| F11 fatality cap | `_compute_intensity_score` |
| F10 static flags | `_apply_time_varying_conflict` |

### Second pass — what that misses

1. **F1 changes published values**, and `sentiment_score` is a model feature via
   the prefix allowlist. Any run whose cache ends before the fetch date currently
   gets a fabricated constant; after the fix it gets NaN + `is_missing_sentiment=1`.
   Downstream that is *correct* but it changes what `stage3` sees, which changes
   `extra_vars`, which changes model inputs. This is not a local edit.

2. **F1 and F2 interact with the report layer.** `report_generator.py:5795` guards
   with `if ... notna().any()`, so an all-NaN sentiment series skips the chart —
   safe. `profile_builder.py:1034` calls `_series_summary` on it — needs checking
   for all-NaN. `signal_ic.py:63` declares `sentiment_score` a "medium"-speed
   signal for IC — an all-NaN column must not crash the IC computation.

3. **F8 (tone) changes the intensity-score signature**, which is imported
   directly by `tests/test_conflict_risk.py:20` and called positionally in 5
   tests. A new required parameter breaks all five. A defaulted keyword parameter
   does not.

4. **F7 (aggregation) changes every conflict score**, which is `conflict_intensity_score`,
   a model feature, **and** a survival threshold input:
   `config/scoring_weights.yml` has `survival_thresholds.conflict_intensity: 0.7`
   **[V]**. So changing the aggregation can flip survival flags, which feeds
   `company_survival_mode_flag`, which is itself a feature and a report section.
   This is the widest ripple in the whole plan.

5. **F3 (count) adds a column** under the `sentiment_` prefix, so it enters
   `extra_vars` automatically. Adding a feature changes model inputs — that must
   be deliberate, not incidental.

6. **F10 (static flags) changes column values over time**, which changes what
   `extra_vars` contains per day and therefore model training data.

7. **P1 (dead column)** — fixing it *activates* a previously-dead vanity
   dimension, which changes vanity scores, which are reported. So the "fix" has
   its own blast radius and must be its own commit with its own before/after.

### Third pass — conclusions that changed the plan

- **F7 must not be bundled.** It reaches the survival threshold path. It gets its
  own commit, its own before/after numbers, and a threshold re-check.
- **F8 must be an additive keyword parameter**, or it breaks 5 tests on import.
- **F1 is a behaviour change masquerading as a bug fix.** It is correct, but it
  must be announced as changing `sentiment_score` from fabricated to NaN.
- **F3's new column must be added deliberately**, with the feature-set
  consequence stated.
- **P1 gets its own commit** because activating a dead dimension changes reports.
- **Sequence matters**: defects before modelling, and the survival-touching item
  last among the scoring changes.

---

## PART 2 — The plan, in commits

Eight commits. Each is independently revertible and has its own gate.

### Commit 1 — P1: fix the dead column reference in `vanity.py`

**File:** `operator1/analysis/vanity.py`

**Change:** `df.get("news_sentiment_score", ...)` → `df.get("sentiment_score", ...)`,
and update the docstring lines 307/313 which name the wrong column.

**Why its own commit:** activating `_sentiment_reality_gap` changes a vanity
sub-score from always-NaN to computed. That is a report-visible change.

**Gate:** before = the function returns all-NaN; after = it returns values on a
fixture where sentiment and declining financial health coincide. Report both.

**Ripple checked:** `vanity.py` is consumed by the report; grep for other readers
of the vanity score before committing.

---

### Commit 2 — F1/F2: stop propagating future news backwards

**File:** `operator1/features/news_sentiment.py`

**Changes:**

1. Add a `reference_date: date | None = None` keyword parameter to
   `compute_news_sentiment`. **[D]** Defaulted so all 3 call sites keep working;
   the 2 production sites are the ones that should pass it.

2. Replace the `bfill` fallback (lines 709-711) with: **no `bfill`.** If the news
   window does not overlap the cache, the series is NaN and
   `is_missing_sentiment = 1`. Absent evidence must read as absent. **[D]** The
   comment currently justifies the `bfill`; that comment is the bug's rationale
   and is replaced with the reason it was wrong.

3. When `publishedDate` is missing (line 694-696), fall back to `reference_date`
   if supplied, else leave the article date as `NaT` rather than stamping
   `today()` on every row. **[D]** Stamping one date is what manufactures the
   constant series.

4. Log a warning when the article dates fall entirely outside the cache window,
   naming both ranges — the current code silently substitutes.

**Pass `reference_date` at both production sites** **[D]**: `main.py` passes
`_backtest_end_date`; `backtest_runner.py` passes `state.end_date`. Both are in
scope **[V]**. `model_tests.py` passes nothing (probe path).

**Gate:**
- Reproduce the old behaviour first: cache Jan-Mar 2023 + one 2026 article →
  every day 0.8. Record it.
- After: same fixture → all NaN, `is_missing_sentiment` all 1, and a warning
  logged. Record both.
- A fixture whose articles *do* fall inside the window must be unchanged apart
  from the removal of `bfill` (which is a no-op when data is present).

**Ripple checked:** three consumers; `report_generator` guards with
`notna().any()`; `profile_builder` and `signal_ic` must tolerate an all-NaN
column — verify each with an all-NaN fixture in the same commit's tests.

---

### Commit 3 — F3: make article count a real confidence signal

**File:** `operator1/features/news_sentiment.py`

**Changes:**

1. ~~Add `sentiment_count` to the result's `columns_added` list~~ — **CORRECTED:
   it is already declared**, in both the empty-articles and main paths. My
   original claim was wrong; checking against the pre-change revision showed it
   present all along. No work needed here.

2. Add a derived `sentiment_confidence` column: a monotone function of
   `sentiment_count` capped at 1.0. **[D]** A mean over 1 headline and over 200
   are not equally trustworthy, and the pipeline already has the count.

3. Optionally shrink `sentiment_score` toward 0 by confidence. **[D] carried as a
   separate sub-commit** — a shrink is a modelling change; the confidence column
   alone is additive.

**Gate:** count 0 → confidence 0; count 1 → low; count ≥ N → 1.0. And assert the
shrink is a no-op for high counts.

**Ripple checked:** `sentiment_confidence` starts with `sentiment_`, so it enters
`extra_vars` automatically **[V]**. That is a **feature-set change** and must be
stated in the commit — it is not a silent extra column.

---

### Commit 4 — F8: consume the GDELT tone we already fetch

**File:** `operator1/features/conflict_risk.py`

**Change:** add `news_tone: float = 0.0` as a **keyword parameter with a default**
to `_compute_intensity_score`, and incorporate it. **[D]** The default is what
keeps the 5 existing tests importing and calling it unchanged **[V]**.

**Design of the term** **[D]:** GDELT tone is negative-for-bad. Map it so
*more negative coverage increases intensity*, and keep the contribution bounded
so it cannot dominate. Simplest defensible form: fold it into the existing
`news_score` rather than adding a fifth weighted component, so the published
weights in `conflict_weights.*` stay meaningful and no reweighting is needed.

**Gate:**
- Same mentions, opposite tone ⇒ different scores, in the right direction.
- Tone 0 ⇒ score identical to today (back-compatible default).
- All five existing range assertions still hold.

**Ripple checked:** signature change is additive; `main.py` reads
`gdelt["avg_tone"]` already **[V]**, so no fetch change.

---

### Commit 5 — F6: make the policy-risk normalisation stable

**File:** `operator1/features/news_sentiment.py`

**Change:** `score = min(1.0, total_hits / max(total_keywords * 0.05, 1))` →
normalise against a **configured saturation count** via `get_weight`, with the
current effective value (3 hits **[V]**) as the default. **[D]** Keeps today's
numbers by default, removes the "adding a keyword silently rescales everything"
coupling, and gives it a config channel like the conflict weights already have.

**Gate:** with the default, scores are **identical** to today for a fixture of
known articles — that is the whole point, and it is a pure refactor at default
settings. Then changing the config changes scores in the expected direction.

**Ripple checked:** `policy_risk_score` and `policy_risk_max` are model features
via the `policy_risk_` prefix **[V]**. At default settings no value moves.

---

### Commit 6 — F11: stop saturating the fatality term at 10,000

**File:** `operator1/features/conflict_risk.py`

**Change:** `min(log10(x+1)/4, 1.0)` → a bounded curve that keeps rising over the
realistic range. **[D]** The current form reaches 1.0 at 1e4, so 50k and 500k
fatalities are indistinguishable. Options: raise the divisor, or use a
saturating curve with a much higher knee (e.g. `x/(x+k)` with a configured k).

**This is a modelling change.** **[D]** Separate commit, before/after numbers, and
it deliberately does *not* ship in the same commit as F8 even though both touch
the same function.

**Gate:** the `active war` assertion (`> 0.7`) must still hold; a fixture with
10k vs 100k fatalities must now differ; peaceful must stay 0.0.

---

### Commit 7 — F7: power-mean aggregation instead of arithmetic

**File:** `operator1/features/conflict_risk.py`

**This is the item the reconnaissance changed.** A pure **geometric** mean —
what INFORM uses — **fails an existing test** **[V]**:

| case | arithmetic | geometric | power p=0.5 |
|---|---|---|---|
| peaceful (all 0) | 0.0000 | 0.0000 | 0.0000 |
| **sanctioned only** | **0.0500** | **0.0000** | **0.0171** |
| fragile + events | 0.3786 | 0.2713 | 0.3329 |
| active war | 0.8067 | 0.7985 | 0.8026 |

The test requires `sanctioned only` to be **> 0.0**. Geometric gives exactly 0.0
because a single zero component kills the product. The **power mean** avoids that,
because a zero contributes `w·0^p = 0` to the *sum* while still enforcing
non-compensability as `p → 0`. **[D]**

**Change:** add a `power_mean(components, weights, p)` with `p` read from config
(`conflict_weights.power`, default chosen so all five existing assertions pass),
where `p → 0` reproduces the geometric limit. **[D]** Giving it a config knob lets
the curve be tuned without a code change, and documents the choice.

**Gate (must all pass):**
- All five existing range assertions.
- Monotonicity: raising any one component never lowers the score.
- Non-compensability: one-maxed-rest-zero scores far below the arithmetic value.
- **Survival-threshold check:** `survival_thresholds.conflict_intensity: 0.7`
  **[V]** — report how many fixture countries cross 0.7 before vs after. This is
  the ripple that made this its own commit.
- Before/after table for every test fixture.

---

### Commit 8 — F10: make static flags time-aware where the data allows

**File:** `operator1/features/conflict_risk.py`

**Finding** **[V]**: the early-return fires for any country without a start date
**or** without `country_conflict_flag`. For the 8 sanctioned-only countries
without a start date, `sanctions_flag` is 1 for every day.

**Change:** bring sanctions and fragile into the time-varying treatment **only
where a start date exists**, and for the remainder mark the flag as
non-time-varying explicitly — a `flags_time_varying: bool` on the result, so
downstream can tell "this flag is constant by construction" from "this flag is
constant because we lack data". **[D]** Do **not** invent start dates for the
other countries: that would be fabrication, and the honest output is to say the
dimension carries no temporal information.

**Gate:** a country with a start date has flags 0 before it; a country without one
carries the marker; the existing Ukraine/Russia tests still pass.

**Ripple checked:** these are cache columns under `conflict_`, so they are model
features. Changing their time profile changes training data — stated in the file.
No test asserts the always-on behaviour **[V]**, so no test needs updating, but
the before/after is recorded.

---

## PART 3 — What is deliberately NOT in this plan

| Item | Why not |
|---|---|
| **VADER → FinBERT (F5)** | Licence gate: the repo's Apache-2.0 covers **code only**; weights and the Financial PhraseBank corpus have separate terms. Not a dependency swap until that is settled. |
| **INFORM's hazard/vulnerability/coping split (C1)** | A structural redesign of the score, not a fix. Would invalidate the learned feature weights; needs its own plan. |
| **ACLED event typing (C2)** | Depends on UCDP providing type fields we are not currently reading; needs a data check first. |
| **Baseline-normalised mention counts (F9)** | Needs a trailing-baseline definition and a decision about the warm-up period. Modelling, sequenced after F7 so the two do not confound each other. |
| **Syndication dedup (F4)** | Needs a dedup key (title normalisation + source); straightforward but its own commit so the effect on counts is measurable alone. |
| **Sensitivity analysis (C5)** | Valuable, but it is a *report* on the weights; it belongs after F7 settles the aggregation. |
| **`supplement.py`** | Has no scoring **[V]**; nothing to fix. |
| **P2** | Absorbed into Commit 8, since it is the same code path. |

---

## PART 4 — Execution order and why

```
1. P1  vanity dead column        — activates dead code; own commit for that reason
2. F1  bfill PIT leak            — defect; changes fabricated data to NaN
3. F3  count as confidence       — additive; states the feature-set effect
4. F6  policy normalisation      — pure refactor at default settings
5. F8  GDELT tone                — additive parameter, no reweighting
6. F11 fatality curve            — modelling; isolated from F8 despite same function
7. F7  power-mean aggregation    — modelling; touches the survival threshold
8. F10 flag time-awareness       — modelling; changes feature time profiles
P2 absorbed into 8.
```

Rationale for the order:

- **Defects first (1, 2).** F1 is fabricated data; P1 is dead code. Neither is a
  modelling choice, and the standing rule in this repo is that correctness
  precedes modelling.
- **Pure refactor before modelling (4 before 5-8).** F6 ships identical numbers at
  defaults, so it cannot confound the later before/after comparisons.
- **F8 and F11 separated** even though both edit `_compute_intensity_score`, so
  each one's effect is measurable alone.
- **F7 last among the scoring changes** because it is the only one that can move a
  **survival threshold**. Putting it last means every earlier change has already
  been measured against a stable survival path.
- **F10 last overall** because it changes per-day feature values, which affects
  model training data rather than a single score.

### Verification, every commit

1. `ruff check` **and** `ruff format --check` — both, not just check (the earlier
   lapse was relying on `check` alone).
2. The affected test file(s), with the before/after numbers recorded in the
   commit message.
3. A full-suite run before the plan is called done.

---

## PART 5 — Open questions I could not settle by reading

These need a decision or a measurement before the relevant commit:

1. **F7's `p` default.** Needs picking so all five assertions pass with margin;
   the table above shows `p=0.5` passes, but the margin on `sanctioned only`
   (0.0171 vs a `>0` bound) should be checked at the actual default weights
   rather than the rounded ones used here.
2. **F1's no-overlap policy.** Options are all-NaN (chosen) or dropping the
   sentiment feature for that run. All-NaN is stated here; if the model handles
   NaN badly the alternative is a flag the aggregator honours.
3. **F3's shrink.** Whether to shrink toward zero by confidence is a modelling
   decision; the plan ships the confidence column first and the shrink only if
   wanted.
4. **F10's marker name.** `flags_time_varying` is proposed; it must not collide
   with the `conflict_` prefix allowlist in a way that adds an unwanted feature —
   it is a bool on the *result*, not the cache, so it should be fine, but the
   commit must verify.

---

## PART 6 — Execution status

| # | Commit | Item | Status |
|---|---|---|---|
| 1 | `6db057c` | P1 vanity dead column | **DONE** — 0 -> 39 non-null; third instance of this drift class in the file |
| 2 | `047c69e` | F1 bfill PIT leak | **DONE** — caught **two more** bfill sites via a module-wide guard |
| 3 | `dfa99d7` | F3 sentiment confidence | **DONE** — additive; stated as a feature-set change |
| 4 | `c26d911` | F6 policy normalisation | **DONE** — verified pure refactor, all scores identical |
| 5 | `cac1919` | F8 GDELT tone | **DONE** — default reproduces old score exactly |
| 6 | — | F11 fatality curve | **NEXT** — modelling; needs before/after |
| 7 | — | F7 power-mean aggregation | **PENDING** — touches the survival threshold; goes last |
| 8 | — | F10 flag time-awareness | **PENDING** — changes per-day feature values |

### Corrections made during execution

- **F3**: my plan claimed `sentiment_count` was "written but not declared in
  `columns_added`". Checking against the pre-change revision showed it was
  declared all along, in both paths. The plan is corrected in place; no work was
  needed there.
- **F1**: the plan budgeted one `bfill` site. There were **three**.
  `policy_risk_score` and `policy_risk_max` had their own identical fallbacks,
  found by a test asserting the module contains no `bfill` at all rather than
  testing the one path I had noticed. That is the argument for guarding a class
  over an instance.
- **F10's premise** was already downgraded to a NOTE during planning after
  checking the call path; it turned out the static-flag issue is real but
  narrower (8 of 13 sanctioned countries lack a start date), which Commit 8
  addresses as a marker rather than by inventing dates.

### Verification pattern used throughout

Both `ruff check` AND `ruff format --check` after every edit, then the affected
suites with JUnit XML rather than log-scraping, then a before/after measurement
recorded in the commit message. Every test written for a defect has a **negative
control** proving it is not vacuous -- for F1, that the old `bfill` behaviour is
reproduced; for F6, that the old expression *would* move when the taxonomy grows.

---

## PART 7 — External research: INFORM, ACLED, GDELT, FinBERT

Researched after the user asked for it. Each finding is tied to a decision.

### INFORM (JRC) — **the aggregation question, answered**

Primary evidence, two independent sources:

1. **inform-mexico** (`plataformapreventiva/inform-mexico`), an explicit port of
   the JRC methodology, states in its README:

   > "Índice de riesgo municipal haciendo **media aritmética entre
   > subdimensiones** ... y posteriormente **media geométrica entre
   > dimensiones**."

   i.e. arithmetic mean *within* a dimension, **geometric mean *across* the three
   dimensions**. Its `estructura_indice.yaml` confirms the three dimensions:
   *Amenazas y Exposición*, *Falta de Capacidades de Respuesta*, *Vulnerabilidad*.

2. **IsItSafeToTravel** (daily-recomputed, uses the INFORM index), methodology:

   > "**Geometric mean, not average** — the 5 pillars combine so that one
   > dangerously low pillar drags the composite down more than a strong one can
   > lift it."

**Decision impact:** this validates F7 (non-compensatory aggregation). The power
mean with `p < 1` is the family that contains the geometric mean, and it was
chosen over the literal product form only because the product form annihilates on
any zero — which broke a pre-existing assertion. F7 stands on sourced ground.

### INFORM — **the missing-data rule (F10's real lesson)**

INFORM's normalisation is documented: indicators are normalised to 0–10 and a
**missing indicator is excluded from its dimension, the remaining weights
re-normalised** — it is never counted as 0. A zero in INFORM means "measured
none", not "unknown".

**Decision impact:** this is exactly the conflation our conflict score had. When
UCDP or GDELT are skipped or fail, the caller passed literal `0` into the score,
which reads as *measured peace*. That is what F10 fixes, in INFORM's own idiom
(exclude + renormalise), rather than by inventing a value.

### ACLED

- Event-level political-violence data, **registration and login required**
  (myACLED) for the Data Export Tool; the codebook is the authoritative schema.
- Fatality records are deliberately conservative and lower than other sources in
  some theatres (their own Sudan note); ACLED says so explicitly.
- **Decision impact:** not adopted. It is behind an account, and its known
  fatality under-count is a documented attribution problem. A note only — no code
  change, consistent with the plan's "ACLED event typing" deferral.

### GDELT

- The DOC 2.0 API is free and keyless (`api.gdeltproject.org/api/v2/doc/doc`),
  which is why the repo uses it. Confirms `tone` semantics: negative = negative
  sentiment, roughly `[-10, +10]` — the range F8's tone normalisation assumes.
- `ArtList` mode returns the matching articles; an empty `articles` list on a
  **200** response means "no matching coverage", which is distinguishable from a
  failed request. That distinction is what F10's `gdelt_answered` needs.
- **Decision impact:** F8's tone range and F10's availability flag are both
  consistent with the documented API.

### FinBERT — the F5 licence gate, now confirmed

From the `ProsusAI/finbert` model card (fetched directly):

- Model **weights: CC BY-NC-SA 4.0** — *"This license restricts commercial use."*
- Training corpus (Financial PhraseBank, Malo et al. 2014): **CC BY-NC-SA 3.0**.
- The GitHub code repo alone is Apache-2.0, which is what made the gate
  ambiguous before.

**Decision impact:** F5 (VADER → FinBERT) stays **blocked on licensing**, and the
reason is now documented with specifics rather than hand-waving: the weights are
non-commercial, and the corpus is non-commercial and share-alike. Two
independent non-commercial terms. Not a dependency swap until that is cleared.
