# Supplement, news-sentiment and conflict-risk scoring — review + research inventory

*2026-12-10. Read at source: `operator1/clients/supplement.py`,
`operator1/features/news_sentiment.py`, `operator1/features/conflict_risk.py`.
Compared against INFORM Risk (EU JRC), ACLED, GDELT, FinBERT, and the OECD/JRC
composite-indicator methodology.*

This is the **full list** — every finding and every candidate method, with what
was measured. Nothing here is implemented yet; the sections are ordered by how
much the change would matter, not by how easy it is.

---

## PART 0 — What the three modules actually are

First, a correction to the premise: **`supplement.py` has no scoring at all.**

| Module | Lines | What it does | Scoring? |
|---|---|---|---|
| `clients/supplement.py` | 564 | Profile enrichment per market: OpenFIGI, Euronext, JPX, TWSE, B3/CVM, CMF Santiago. Fills sector/industry/identifiers. | **None.** No confidence, no weights, no fuzzy matching. It is a fetcher. |
| `features/news_sentiment.py` | 780 | Fetches headlines (GNews + local RSS), scores them (Gemini → VADER → keyword), aggregates to a daily series. | Yes — see Part 1. |
| `features/conflict_risk.py` | 1,271 | UCDP events + GDELT news + static country flags → a 0–1 conflict intensity score. | Yes — see Part 2. |

So the comparable-project research applies to **two** modules, not three.

---

## PART 1 — News sentiment: findings

### F1. `bfill` propagates FUTURE news backwards into the past (PIT violation)

`news_sentiment.py:704-710`:

```python
daily_sentiment = daily["sentiment_mean"].reindex(cache.index, method="ffill")
if daily_sentiment.isna().all() and not daily.empty:
    daily_sentiment = daily["sentiment_mean"].reindex(cache.index, method="bfill")
```

The comment explains the intent: GNews returns articles from *now*, which for a
backtest window in the past lands entirely outside the cache, so `ffill` yields
all-NaN and a `bfill` "fallback" is used.

**Measured what that fallback does.** With a cache covering Jan–Mar 2023 and one
article dated 2026-12-10:

```
ffill result all-NaN:  True
bfill fills the PAST with a FUTURE article's score:  0.8
   same value at every row: True
```

Every in-window day — including 2023-01-03 — receives the sentiment of an article
published **years later**. That is look-ahead by construction, in the same file
family where the point-in-time merge spends most of its effort preventing exactly
this.

This is the same class of defect as F1b in the cache work, and it is the one I
would fix first. Note it is *not* merely a backtest artifact: any run whose cache
window ends before the fetch date gets a fabricated constant series.

**Candidate fix:** derive the article date from the cache's reference date rather
than `today()`, and drop the `bfill` entirely — absent news should be NaN, with
`is_missing_sentiment = 1`, which the code already sets elsewhere.

### F2. A single source date is used for the whole series when dates are absent

`news_sentiment.py:694-696`:

```python
else:
    # Last resort: assign today's date to all
    articles["date"] = pd.Timestamp.now().normalize()
```

When the article frame has no `publishedDate`, every article gets *today*, so the
grouped series has exactly one date and the entire cache receives that one value.
Combined with F1 this is how a constant fabricated series is produced.

### F3. `sentiment_count` is computed and never used

```python
cache["sentiment_count"] = daily_count.astype(int)
```

Searched the tree: **no consumer**. So a day with 1 article and a day with 200
articles produce equally-weighted `sentiment_score` values, and nothing records
how thin the evidence was.

This matters because the sample size *is* the confidence here. A mean over 1
headline and a mean over 200 have wildly different reliability, and the pipeline
already has the count in hand.

### F4. Equal-weight mean across articles, no recency or relevance weighting

`daily = articles.groupby("date").agg(sentiment_mean=("sentiment", "mean"))`

Every headline counts the same regardless of how prominently it mentions the
company, how recent it is within the day, or how often the same story is
syndicated. Syndication is a real issue: one wire story republished 30 times
would outvote 5 independent stories.

### F5. VADER is the fallback, and VADER is a general-language lexicon

`_keyword_score` prefers VADER, else a hand-built keyword set. VADER is tuned for
social-media text; on financial text its known failure is domain vocabulary —
"liability", "tax", "cost", "beat", "miss", "downgrade" are not sentiment words in
general English the way they are in finance.

FinBERT exists precisely for this (BERT further trained on a finance corpus). Its
licensing is worth noting before adoption: the **Apache-2.0 covers only the
training code**; the weights are on Hugging Face under their own terms, and the
training data (Financial PhraseBank) has its own licence.

### F6. Policy-risk score normalises by a magic constant

`_compute_policy_risk_score`:
```python
total_keywords = sum(len(kws) for kws in _POLICY_RISK_TAXONOMY.values())
score = min(1.0, total_hits / max(total_keywords * 0.05, 1))
```

The `* 0.05` means "5% of all taxonomy keywords present = maximum score". That is
a threshold with no derivation, and because it divides by the *total* taxonomy
size, **adding keywords to any category silently rescales every score**. A
config-driven or count-based normalisation would be stable under edits.

---

## PART 2 — Conflict risk: findings

### F7. It uses a weighted ARITHMETIC mean; the standard uses a geometric mean

`_compute_intensity_score` combines four components with configurable weights:

```python
intensity = (
    w_event * event_score + w_fatality * fatality_score + w_flag * flag_score + w_news * news_score
)  # 0.40/0.20/0.25/0.15
```

INFORM Risk (EU JRC) — the reference composite for exactly this kind of
country-risk score — aggregates its dimensions with the **geometric mean**, and
states the reason in its methodology. The property that separates the two is
**compensability**: an arithmetic mean lets a high component hide a low one; a
geometric mean does not.

Measured on our own shape (4 components):

| case | arithmetic | geometric | ratio |
|---|---|---|---|
| one signal maxed, rest zero | **0.250** | **0.00014** | 1779x |
| one catastrophic, rest low | 0.288 | 0.106 | 2.72x |
| two high, two low | 0.500 | 0.300 | 1.67x |
| all moderate | 0.500 | 0.500 | 1.00x |

Read the first row: "one maximal signal and nothing else" scores **0.25** under
our arithmetic mean. A country with 200 events and zero fatalities, zero
sanctions and no news is not 25% conflicted on a 0–1 scale — it is conflicted
along one dimension and silent along three, which is what the geometric mean
reports. Note also that the two forms coincide when all components are equal, so
this is a change to *shape*, not a global rescale.

**This is a modelling change and needs its own before/after**, per the standing
rule in this repo. It is listed first among the conflict items because it is the
largest single difference from the standard method.

### F8. `news_tone` is computed, stored, and never reaches the score

Traced end to end:

- `_fetch_gdelt_conflict_news` computes `avg_tone` (line 624).
- `assess_conflict_risk` reads it into `news_tone` (line 800) and stores it on the
  result (`result.news_conflict_tone`).
- `_compute_intensity_score(...)` is then called **without a tone argument**
  (lines 806-814). Its signature has `news_mentions` and no tone.

So the *polarity* of coverage is discarded and only the *volume* counts. Ten
neutral articles and ten "massacre" articles score identically. GDELT already
gave us the tone; we paid the API call and threw the signal away.

### F9. All news weight goes to raw mention count, with hard-coded knees

```python
elif news_mentions < 10: news_score = news_mentions / 20.0
else:                    news_score = min(0.5 + (news_mentions-10)/80.0, 1.0)
```

Two facts make raw counts weak as a signal: media volume scales with country size
and press freedom, and it is dominated by *amplification* rather than severity.
The standard practice is to normalise by a baseline (the country's own trailing
coverage, or a peer group) so "unusual for this country" is what scores, not
"this country is big".

### F10. Static country flags carry 25% with binary values

`flag_score` = 0.6 active war + 0.05 sanctions + 0.05 fragile, capped at 1.0. A
country on the active-war list gets 0.6 of a component that is 25% of the total,
i.e. 0.15 of the final score, **regardless of whether anything happened this
quarter**. The start-date handling (`_apply_time_varying_conflict`) mitigates this
for the ~20 countries with a known start date, which is a good design — but it is
a hand-maintained table, and its default for an unlisted country is "always on".

### F11. The fatality term saturates at 10,000

```python
fatality_score = min(math.log10(fatalities_30d + 1) / 4.0, 1.0)
```

`log10(x)/4` reaches 1.0 at x = 10,000. Beyond that, 50,000 and 500,000
fatalities score identically. Log scaling is the right instinct — the difference
between 2 and 20 matters more than between 20,000 and 20,020 — but a cap at 1e4
compresses the top of the range where the most severe conflicts live.

### F12. `date.today()` anchors the event window in three places

Lines 382, 461, 735 use `date.today()`. So a backtest over 2023 fetches "events
in the last 30 days" *as of today* and maps them onto 2023 dates. Same class as
F1: a non-PIT anchor inside a pipeline whose central invariant is PIT.

---

## PART 3 — What the comparable projects offer

### C1. INFORM Risk (EU JRC) — geometric aggregation with a stated rationale

**Take:** the aggregation form (F7). INFORM documents *why* it uses the geometric
mean at dimension level; the property is non-compensability. Their published
methodology also covers normalisation to a common 0–10 scale before aggregation,
and a stated treatment of missing components. Both map directly onto our
`conflict_intensity_score` construction.

**Also worth taking:** their distinction between *hazard & exposure*,
*vulnerability* and *lack of coping capacity*. Ours collapses "conflict is
happening" and "the country cannot cope" into one score; INFORM keeps them as
separate dimensions and combines at the end. That structure would make our
`fragile_state_flag` a coping-capacity input rather than a flat 5% component.

### C2. ACLED — fatality accounting with explicit caveats

**Take:** their practice of publishing fatality figures *with a documented
interpretation caveat* rather than as a bare number. Our F11 saturation is the
same problem — a single number whose upper range is compressed hides that
distinction. ACLED also distinguishes event types (battles, explosions,
protests, riots, strategic developments) rather than summing them, which is a
better fit than our single `events_30d`.

### C3. GDELT — the tone dimension we already fetch (F8)

**Take:** actually consume the tone. GDELT's tone is a documented scale spanning
strongly negative to strongly positive, and averaging it over a filtered article
set is exactly the "polarity of coverage" signal F8 shows we discard. No new
dependency — the data is already in hand.

### C4. FinBERT — finance-domain sentiment (F5)

**Take:** as an *optional* backend alongside VADER, in the same fallback chain
the module already has (Gemini → VADER → keyword). Licences must be checked
first: the repo's Apache-2.0 covers the code only, not the weights or the
training corpus. That is a real adoption gate, not a formality.

**Not take:** replacing VADER outright. The existing chain degrades gracefully and
a heavier model should be additive.

### C5. OECD/JRC Handbook on Constructing Composite Indicators

**Take:** the *method*, not the code. It is the canonical reference for the
choices we are making ad hoc — direction of indicators, normalisation, weighting,
aggregation, and sensitivity analysis. Two concrete items:

- **Sensitivity analysis is part of the method.** A composite's weights should be
  perturbed to show the ranking is not an artefact of the chosen numbers. Our
  weights are already config-driven (`conflict_weights.*`), so this is nearly
  free to add.
- **Document the aggregation choice.** The handbook's point is that arithmetic
  vs geometric is a *modelling decision with consequences*, not an implementation
  detail. Our F7 is precisely that decision, currently unremarked.

### C6. Article-count and relevance weighting (F3, F4)

**Take:** the count already collected (`sentiment_count`) as an explicit
confidence weight, and deduplication by syndication. This is not from one project
— it is the standard fix for "N reprints of one wire story dominating".

### C7. Baseline-normalised media volume (F9)

**Take:** normalise mention counts against the country's own trailing baseline
rather than an absolute knee at 10/80. The pipeline already has the cache history
to compute it.

---

## PART 4 — Consolidated list, ordered by impact

| # | Item | Type | Evidence |
|---|---|---|---|
| 1 | `bfill` propagates future news backwards (F1, F2, F12) | **PIT violation** | Reproduced: one 2026 article fills every 2023 day |
| 2 | `news_tone` fetched, stored, never scored (F8) | **Dead signal** | Trace: computed L624, read L800, not passed L806 |
| 3 | Arithmetic vs geometric aggregation (F7) | **Modelling** | Measured: 0.250 vs 0.00014 for one-signal-maxed |
| 4 | `sentiment_count` computed, never used (F3) | **Missing confidence** | No consumer in the tree |
| 5 | Policy-risk normalisation rescales on edit (F6) | Robustness | Divides by total taxonomy size |
| 6 | Fatality cap at 1e4 (F11) | Modelling | `log10(x)/4` saturates |
| 7 | Static flags carry 25% unconditionally (F10) | Modelling | 0.6 × 0.25 = 0.15 fixed |
| 8 | No count/relevance weighting, no syndication dedup (F4) | Quality | Equal-weight mean |
| 9 | VADER is general-language (F5) | Quality | Finance vocabulary mismatch |
| 10 | Absolute mention knees at 10/80 (F9) | Modelling | Not baseline-normalised |
| 11 | INFORM dimension split (hazard / vulnerability / coping) | Structure | C1 |
| 12 | ACLED event typing instead of one count | Structure | C2 |
| 13 | Sensitivity analysis on the weights | Method | C5 |
| 14 | OECD handbook documentation of aggregation | Method | C5 |

### What I would do first, and why

Items 1 and 2 are **not modelling changes** — they are a look-ahead bug and a
discarded signal, and both are fixable without moving any published number except
where the number was fabricated. They also match the standing rule that
correctness precedes modelling.

Item 3 is the largest *modelling* difference from the standard method, and it
needs its own before/after measurement, so it should be sequenced after 1 and 2
rather than bundled with them.

### What I am not claiming

- `supplement.py` has no scoring to review (Part 0) — the premise that it did was
  wrong, and I checked before analysing it.
- INFORM's method is documented on its public methodology page; I could not
  retrieve the OECD handbook PDF (the download truncated), so C5 is the method as
  commonly stated rather than a quote, and column-level weighting specifics would
  need the document before being treated as authoritative.
- I did not run the news or conflict modules against live APIs, so the findings
  are from reading the code and from reproducing the array logic offline.
