# Plan: a real company taxonomy — normal, whale, and private

*2026-12-12. Status: PLAN + implementation. **[V]** = verified this session with
the measurement shown; **[D]** = design decision with its reason.*

The user's own words: *"These were incomplete ideas I wanted to make clear to have
a distinct between normal companies and international whales; the current
implementation is kind of sloppy."* It is, and the measurement below says exactly
how. This plan names the concepts, gives each one home, and documents them.

---

## PART 0 — What exists today **[V]**

Three *unrelated* mechanisms are trying to express one idea:

| Mechanism | Where | What it actually expresses |
|---|---|---|
| `config/whale_competitors.yml` + `_load_static_competitors()` | `steps/entity_discovery.py:212-276` | a sector→industry→company registry used as an **LLM-failure fallback** |
| `is_private_company(cache)` | `features/private_company_proxies.py:111` | "the cache has fewer than 5 non-NaN `close` values" |
| `get_mcap_survival_floor(market_cap)` | `models/monte_carlo.py:52-67` | five market-cap tiers, used only to floor a survival probability |

Plus **scattered** mega-cap special-casing in at least four files:
`survival_mode.py:118` (tech mega-caps and current_ratio), `survival_mode.py:278`
(absolute cash floor), `financial_health.py:1175` and `:1221` (mega-caps scoring
"Weak"), `multi_frequency_runner.py:362`.

So the concept exists five times, is named inconsistently ("whale", "mega-cap",
"private"), and no single place can answer *"what kind of company is this?"*

---

## PART 1 — Five measured defects

### D1. `target_industry` is accepted and never used **[V]**

```python
def _load_static_competitors(target_ticker, target_sector, target_industry) -> ...:
    sector_lower = (target_sector or "").lower()...
    (target_industry or "").lower().replace(" ", "_").replace("&", "and")   # line 231
```

Line 231 is a bare expression: the normalised industry is computed and **thrown
away**. Measured: `mentions target_industry: 2` (the parameter and the call),
`mentions industry_lower: 0`.

**Consequence:** the registry's *industry* dimension is dead. `technology/
semiconductors` and `technology/software` collapse into one bucket, and
`candidates[:10]` then returns the first ten companies in YAML order regardless of
which industry the target is in.

### D2. The sector matcher is a guess with a silent threshold **[V]**

```python
sector_match = any(kw in sector_lower for kw in sector_key.lower().split("_")) or any(
    kw in sector_key.lower() for kw in sector_lower.split("_") if len(kw) > 3
)
```

The `len(kw) > 3` filter is undocumented and drops short but meaningful tokens.
Against the real sector label the SEC supplies — `"Electronic Computers"` for
Apple, per `fix-plan-12-remaining-aapl-backtest-issues.md` — no registry key
(`technology`, `energy`, `financials`, …) matches, so **the whale path silently
returns nothing for the exact companies the registry was written for**.

### D3. Every static candidate claims `match_score=85` and loses `market_cap` **[V]**

`:265-267`: `match_score=85` is hardcoded for a *sector-only* guess, and
`market_cap=None` for every entry — **even though the registry's whole purpose is
mega-caps**. The size information the registry implies is discarded at the point
of construction, so nothing downstream can use it.

### D4. `is_private_company` conflates three different facts **[V]**

Its own docstring: *"the company is either private, delisted, or the OHLCV fetch
failed"* — three situations with different correct behaviour, behind one boolean.
A transient network failure marks a public company "private" and switches the
whole pipeline to equity-value proxies.

### D5. No size classifier, so five call sites re-invent one **[V]**

`get_mcap_survival_floor` is the only place with explicit tiers
(`200e9 / 10e9 / 2e9 / 300e6`), but it is in `monte_carlo` and returns a *floor*,
not a classification. Every other size-sensitive site hardcodes its own concept —
"mega-cap" appears as a comment in four files with no shared definition.

---

## PART 2 — The taxonomy

### 2.1 What is being distinguished **[D]**

The user's distinction is real and has three axes, which the current code mixes
into one:

| Axis | Question | Values | Where it belongs |
|---|---|---|---|
| **Disclosure** | does the company file financials? | `listed` / `private` | drives proxy computation |
| **Data** | do we have price data? | `priced` / `unpriced` | drives which models can run |
| **Size & reach** | is it a global mega-cap? | `micro` … `whale` | drives thresholds, peer sets, survival floors |

`is_private_company` answers axis 2 while claiming axis 1. That conflation is why
the code is sloppy, not the naming.

### 2.2 The module: `operator1/company_class.py`

```python
class Disclosure(StrEnum):  # axis 1
    LISTED = "listed"
    PRIVATE = "private"


class Pricing(StrEnum):  # axis 2
    PRICED = "priced"
    UNPRICED = "unpriced"  # delisted, private, OR a failed fetch -- distinguished separately


class SizeTier(StrEnum):  # axis 3
    MICRO = "micro"  # < $300M   (Fama-French small/micro boundary)
    SMALL = "small"  # $300M - $2B
    MID = "mid"  # $2B - $10B
    LARGE = "large"  # $10B - $200B
    WHALE = "whale"  # >= $200B
```

Plus one function that answers everything at once:

```python
@dataclass(frozen=True)
class CompanyClass:
    disclosure: Disclosure
    pricing: Pricing
    size: SizeTier
    is_whale: bool  # >= WHALE_THRESHOLD *and* internationally listed
    reason: str  # why, in one clause -- this is the documentation


def classify_company(cache, *, profile=None, market_id="") -> CompanyClass: ...
```

**[D] `reason` is a required field.** Every classification decision in this repo
that went wrong did so silently (`return_5d`, `lstm_enabled`, the discarded
industry). A one-clause reason makes the *basis* inspectable, which is the same
discipline as the plan docs' `[V]`/`[D]` markers.

**[D] `whale` needs two conditions, not one.** Market cap alone makes a
domestic-only mega-cap a "whale"; the user's distinction is *international*
whales. So `is_whale` requires size ≥ threshold **and** a market outside the
target's own. That is the distinction the registry's `market:` field was already
carrying and nothing read.

### 2.3 What it is built from — and why

| Input | Source | Why |
|---|---|---|
| `close` non-NaN count | `cache` | the existing `is_private_company` test, kept but **renamed** to what it measures |
| `market_cap` | `cache` or `profile` | already fetched; see `fix-shares-outstanding...md` |
| `market_id` | run parameters | for the international condition |

**[D] No new data is fetched.** Every input already exists in the cache or the
profile, so the classifier cannot fail because of a network call — the same rule
`_load_static_competitors` was written under ("Zero API calls, zero LLM calls").

---

## PART 3 — Refining the whale registry

Three changes, each fixing a measured defect.

### 3.1 Give the registry its missing dimensions

Current entry: `{ticker: NVDA, name: NVIDIA Corporation}`. Proposed:

```yaml
technology:
  semiconductors:
    - {ticker: NVDA, name: NVIDIA Corporation, market: us_sec_edgar, cap_tier: whale}
    - {ticker: TSM,  name: Taiwan Semiconductor, market: tw_mops,     cap_tier: whale}
```

**[D] `cap_tier` is declared, not derived.** A static registry whose purpose is
mega-caps should state which tier each entry belongs to, so a name entering the
list without a tier is a visible omission rather than a silent default. The
existing `market:` field becomes *required* for the international test.

**[D] A test asserts every entry has both fields** — the registry is data, and
data that nothing validates drifts.

### 3.2 Match on industry, not just sector

Fix D1 by actually using the normalised industry:

```python
industry_lower = (target_industry or "").lower().replace(" ", "_")
# prefer an exact industry bucket; fall back to the whole sector at a LOWER score
```

**[D] The fallback score must be lower, not equal.** A sector-only match is weaker
evidence than an industry match, and D3 showed what happens when every static
candidate claims 85: the confidence is uninformative. Proposed: 85 for an exact
sector+industry match, 60 for sector-only. That makes `match_score` mean something.

### 3.3 The cap becomes explicit and ordered

`candidates[:10]` takes YAML order. Replace with: rank by (exact industry match,
declared tier) then cap. **[D] Deterministic, not alphabetical** — a cap that
depends on YAML edit order means adding a competitor can silently evict another.

---

## PART 4 — Ripple analysis

### R1. Who reads `is_private_company` directly? **[V]**

`features/private_company_proxies.py` (3 sites), `monitoring/model_tests.py:153`,
and `pipeline_state.is_private` set from the run. **[D]** `is_private_company`
stays as a **deprecated alias** delegating to `classify_company(...).pricing is
UNPRICED`, so no caller breaks and the rename is visible.

### R2. The five scattered mega-cap sites **[V]**

`survival_mode.py:118`, `:278`, `financial_health.py:1175`, `:1221`,
`multi_frequency_runner.py:362`. **[D]** These are **not** rewritten in this
change. They are threshold calibrations whose behaviour must not move; the plan
records each so a later change can point them at `SizeTier`. Rewriting them
without a before/after would violate the repo's own rule.

### R3. The dead industry line **[V]**

Line 231 becomes a real binding. This **changes behaviour** for any target whose
sector matched but whose industry did not: previously all sector companies were
returned, now fewer, correctly. Gated on a test that a `technology/semiconductors`
target does not receive software companies.

### R4. Second pass — what the first missed

- **`match_score` is consumed?** Checked: it is stored on `LinkedEntity` and read
  by ranking. Changing 85→60 for sector-only matches therefore **does** affect
  ranking order. Recorded as an intended change, gated on a before/after.
- **The registry has no `industrials/…` for several sectors actually present**
  (`consumer/retail`, `telecom/carriers`). Adding tiers does not require filling
  gaps, but a test should report coverage rather than pretend it is complete.
- **`LinkedEntity.market_cap` is `None`** at the static path (`:266`) while the
  PIT path fills it (`:312`). Populating it from the registry is possible **only**
  if the registry carries a cap — which proposed 3.1 does not add. Stated as a
  known limitation rather than silently left.

### R5. Third pass — still missing

- No test currently exists for `_load_static_competitors` at all. Every defect in
  PART 1 was found by reading, not by a failing test.
- `whale_competitors.yml` is loaded with `except (FileNotFoundError, Exception)`
  — a bare `Exception` that swallows a malformed YAML file and returns `[]`
  silently. That is the `HAR-RV` pattern again: a fallback that hides a defect.

---

## PART 5 — Documentation

The user asked for these to be documented. Three places, because they serve
different readers:

1. **`operator1/company_class.py` module docstring** — the three axes, why each
   exists, and what `is_private_company` was conflating. This is where a coder
   looks.
2. **`config/whale_competitors.yml` header** — the registry's contract: what
   `market` and `cap_tier` mean, that they are required, and that the list is a
   *fallback*, not the primary discovery path.
3. **`plans/company-taxonomy.md`** — this document, kept as the reasoning record.

**[D] A `docs/` entry is not created.** The repo documents concepts in module
docstrings and `plans/`; adding a third surface would create a place to go stale.

---

## PART 6 — Execution order and gates

| # | Step | Gate |
|---|---|---|
| 1 | `company_class.py` with the three enums, `CompanyClass`, `classify_company` | unit tests over synthetic caches covering all three axes |
| 2 | `is_private_company` delegates (alias) | existing tests unchanged; new tests assert the alias agrees |
| 3 | Registry gains `market` + `cap_tier`; validator test | every entry has both; the test names any omission |
| 4 | Fix the discarded industry line; industry-first matching with a lower sector-only score | `technology/semiconductors` target receives no software companies |
| 5 | Deterministic ordering + explicit cap | adding an entry does not evict an unrelated one |
| 6 | Replace the bare `except Exception` around the YAML load | a malformed registry is reported, not silently emptied |

**Not in scope:** rewriting the five mega-cap threshold sites (R2).

---

## PART 7 — Verification

```bash
ruff check . && ruff format --check .
.venv/bin/python -m pytest tests/test_company_class.py tests/test_whale_registry.py -q
# full suite -> GitHub CI, not this laptop
```

Acceptance criteria:

1. `classify_company` answers all three axes for a priced large-cap, an unpriced
   private company, and a foreign mega-cap.
2. A cache with no `close` is `UNPRICED` and the *reason* says whether that is
   "no price source" or "fetch returned nothing" — the distinction D4 lost.
3. `is_private_company` still returns what it always did (alias verified).
4. Every registry entry declares `market` and `cap_tier`.
5. A semiconductors target gets no software competitors.
6. A malformed registry raises or warns; it does not silently return `[]`.