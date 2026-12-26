# F18 triage: which config leaves are actually unread

*2026-12-14. Measured, not recalled. Closes the F18 open item in `RESEARCH_STATE.md`.*

## The claim being tested

> **F18** — "152 unreferenced config keys, but 5+ are data-driven … needs per-key reading; not
> safe to bulk-delete."

That number came from an earlier scan of mine, and **my scans have produced false positives
before** (F17: `timed`, `_distribute_flow`, `_interpolate_stock` all flagged dead while
documented or used). So this re-measures from scratch instead of trusting the count.

## Method

An AST scan (`$ALPHACODE_SCRATCH_DIR/f18_triage.py`) that separates three cases a grep conflates:

| Class | Meaning |
|---|---|
| **NAMED** | the leaf's name appears as a string literal in our code |
| **DATA-DRIVEN** | the *parent* mapping is iterated (`.items()`, `.values()`, `for … in`), so every leaf under it is read without its name appearing — **these are the destabilising false positives** |
| **UNREAD** | neither |

## Result: the 152 figure is REFUTED

```
config files scanned : 15
total leaves         : 2779
  NAMED        2412
  DATA-DRIVEN  290
  UNREAD       77
```

**77, not 152.** And most of the 77 are *structural* artifacts, not dead keys: the scanner lists
list items and nested sub-keys (`archetypes.gfc_2008.macro_triggers.[0]`,
`sector_median_return_21d.formula`) which are consumed as whole structures. So **77 is an upper
bound, not a count of deletable keys.**

## The real finding: one config FILE is dead, and it lies about itself

`config/country_survival_rules.yml` (66 lines) is **never loaded**. The exact string
`country_survival_rules` appears in **zero** code locations — every grep hit was
`country_survival_mode_flag`, a different name in `cache_handler.py` / `types.py`.

**And its own header is false:**

> `# These thresholds are loaded by operator1/analysis/survival_mode.py`

`survival_mode.py:781` loads **`country_protection_rules.yml`** instead. Its module docstring
says so at line 25 ("All thresholds are loaded from `config/country_protection_rules.yml`").
So the dead file documents a wiring that does not exist — the same defect class as F09/F11/F24:
a declaration that nothing enforces.

## Is it safe to delete? Only partly — verified key by key

| Dead file trigger | Value | Live file equivalent | Verdict |
|---|---|---|---|
| `credit_spread > 5.0` | 5.0 | `credit_spread_pct: 5.0` | **redundant** |
| `unemployment_surge delta > 3.0 / 126d` | 3.0 | `unemployment_rise_pct: 3.0`, `unemployment_rise_months: 6` | **redundant** (126d ≈ 6 months) |
| `yield_curve_inversion < -0.5` | −0.5 | `yield_curve_slope: -0.5` | **redundant** |
| `fx_crisis > 20.0` | 20.0 | `fx_volatility_pct: 20.0` | **redundant** |
| `extreme_policy_rate > 15.0` | 15.0 | *(absent)* | **not in the live file** |
| **`proxy_triggers`**: `inflation_crisis > 15`, `reserves_depleted < 3`, `current_account_crisis < -8` | — | *(absent)* | **3 triggers exist ONLY here** |

**So bulk deletion would lose four thresholds**: `extreme_policy_rate` plus the three proxy
triggers. That is exactly the failure the F18 entry warned about, confirmed by measurement rather
than assumed.

## Decision

1. **Do not delete the file blind.** Four threshold definitions exist only in it.
2. **Preserve `proxy_triggers` and `extreme_policy_rate`**: move them into
   `country_protection_rules.yml` under a clearly-named block, so the values survive in the file
   that is actually loaded — and so a future reader finds them where the code looks.
3. **Delete the five redundant triggers** from the dead file, and **delete the file's false
   header claim** along with it.
4. Record the outcome here and in `RESEARCH_STATE.md` so F18 is closed rather than re-derived.

## What this triage does NOT establish

- It does not prove the remaining 77 "UNREAD" leaves are all alive. They are **an upper bound
  with known structural false positives**; a genuine per-key pass would need to trace each
  consumer by hand.
- It does not touch the four `global_config` leaves with zero code refs
  (`rate_limit_burst`, `filing_extraction_max_filings`, `filing_extraction_stage_size`,
  `filing_extraction_stage_pause_s`). Those look genuinely dead but are **separate** keys in a
  file that is heavily used; removing them is a one-line change with its own risk (a caller may
  read them via `cfg.get` with a different name pattern my scan missed). Recorded as the next
  concrete step, not done here.