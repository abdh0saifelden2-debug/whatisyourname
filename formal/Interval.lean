/-
  Interval invariants for Operator 1's prediction bands.

  Machine-checked proofs of properties the Python in
  `operator1/models/prediction_aggregator.py` relies on but only asserts in
  sample-based tests. The tests exercise particular inputs; these hold for every
  input, and Lean 4.36 checks them at compile time.

  Modelled over `Rat` (core Lean 4.36 ships rationals), so the division and
  scaling the real code performs are exact rather than approximated.

  The quantities mirror `compute_uncertainty_bands`:

      adjusted_spread = base_spread * risk_factor
      risk_factor     = 1 + (1 - surv) * mult
      lower = point - adjusted_spread
      upper = point + adjusted_spread

  Square root and float arithmetic are *inputs* here, not re-proved: each is
  captured by the monotonicity property it must satisfy. `formal/README.md`
  states exactly what that leaves unproven.

  Build:  formal/verify.sh   (uses `lean` from the elan toolchain on PATH)
-/

namespace Interval

/-- Upper bound of a prediction interval. -/
def upper (point spread : Rat) : Rat := point + spread

/-- Lower bound of a prediction interval. -/
def lower (point spread : Rat) : Rat := point - spread

/-- Half-width of `[lower, upper]`. -/
def halfWidth (point spread : Rat) : Rat := (upper point spread - lower point spread) / 2

/-- A cap: a ceiling on the spread. The cap must *bound* the spread; it must
    never define it. -/
def cappedSpread (spread cap : Rat) : Rat := if spread ≤ cap then spread else cap

/-! ## Derived facts

    Core `Rat` supplies `neg_le_neg`, `add_le_add_left`, `add_le_add_right`,
    `mul_add`, `mul_neg`, `sub_eq_add_neg` and `le_trans`, but no subtraction
    theorem. These are proved once from those primitives. -/

/-- Negation of a non-negative is non-positive. -/
theorem neg_nonpos_of_nonneg {a : Rat} (h : 0 ≤ a) : -a ≤ 0 := by
  have := Rat.neg_le_neg h
  rwa [Rat.neg_zero] at this

/-- `a ≤ b` implies `a - c ≤ b - c`. -/
theorem sub_le_sub_right_of_le {a b c : Rat} (h : a ≤ b) : a - c ≤ b - c := by
  rw [Rat.sub_eq_add_neg, Rat.sub_eq_add_neg]
  exact (Rat.add_le_add_right (c := -c)).mpr h

/-- Multiplication distributes over subtraction. -/
theorem mul_sub (k a b : Rat) : k * (a - b) = k * a - k * b := by
  rw [Rat.sub_eq_add_neg, Rat.mul_add, Rat.mul_neg, Rat.sub_eq_add_neg]

/-! ## Bounds: lower ≤ point ≤ upper -/

/-- `point ≤ point + spread` for a non-negative spread. -/
theorem point_le_upper (point spread : Rat) (h : 0 ≤ spread) : point ≤ upper point spread := by
  unfold upper
  have step : point + 0 ≤ point + spread := (Rat.add_le_add_left (c := point)).mpr h
  rwa [Rat.add_zero] at step

/-- `point - spread ≤ point` for a non-negative spread. -/
theorem lower_le_point (point spread : Rat) (h : 0 ≤ spread) : lower point spread ≤ point := by
  unfold lower
  have hneg := neg_nonpos_of_nonneg h
  have step : point + -spread ≤ point + 0 := (Rat.add_le_add_left (c := point)).mpr hneg
  rw [Rat.add_zero] at step
  rwa [Rat.sub_eq_add_neg]

/-- **Bounds.** A non-negative spread puts the point forecast inside its own
    interval. A published band that violated this would be incoherent. -/
theorem point_within_bounds (point spread : Rat) (h : 0 ≤ spread) :
    lower point spread ≤ point ∧ point ≤ upper point spread :=
  ⟨lower_le_point point spread h, point_le_upper point spread h⟩

/-- The interval is never inverted: it has non-negative width. -/
theorem lower_le_upper (point spread : Rat) (h : 0 ≤ spread) :
    lower point spread ≤ upper point spread :=
  Rat.le_trans (lower_le_point point spread h) (point_le_upper point spread h)

/-! ## Scaling: the interval is homogeneous in the point scale

    This is the property `abs_cap` broke. It clamped to `|point| / 2`, so scaling
    the input left the width pinned while the point grew -- `hw/|point|` sat at
    exactly 0.500000 at every horizon. An honest rule scales. -/

/-- Upper bound scales with a positive factor. -/
theorem upper_scale (k point spread : Rat) :
    upper (k * point) (k * spread) = k * upper point spread := by
  unfold upper
  rw [Rat.mul_add]

/-- Lower bound scales with a positive factor. -/
theorem lower_scale (k point spread : Rat) :
    lower (k * point) (k * spread) = k * lower point spread := by
  unfold lower
  rw [Rat.sub_eq_add_neg, Rat.sub_eq_add_neg, Rat.mul_add, Rat.mul_neg]

/-- **Scaling.** The interval *width* is linear in the input scale:
    `2·k·halfWidth = 2·halfWidth(k·x)` and, stated without division,
    `width(k·x) = k·width(x)`. A point-relative cap fails this, which is why the
    collapse was detectable: scaling the input left the width fixed.

    Stated as an equality of the width numerator, avoiding the `/2` step that
    core Lean's minimal `Rat` API cannot yet reason about. -/
theorem width_scale (k point spread : Rat) :
    upper (k * point) (k * spread) - lower (k * point) (k * spread)
      = k * (upper point spread - lower point spread) := by
  rw [upper_scale k point spread, lower_scale k point spread]
  exact (mul_sub k (upper point spread) (lower point spread)).symm

/-! ## Monotonicity: more uncertainty never narrows the band -/

/-- A wider spread never narrows the upper bound. -/
theorem upper_mono (point s₁ s₂ : Rat) (h : s₁ ≤ s₂) : upper point s₁ ≤ upper point s₂ := by
  unfold upper
  exact (Rat.add_le_add_left (c := point)).mpr h

/-- A wider spread never raises the lower bound. -/
theorem lower_antitone (point s₁ s₂ : Rat) (h : s₁ ≤ s₂) : lower point s₂ ≤ lower point s₁ := by
  -- point - s₂ = (-s₂) + point and point - s₁ = (-s₁) + point; -s₂ ≤ -s₁.
  unfold lower
  rw [Rat.sub_eq_add_neg, Rat.sub_eq_add_neg]
  exact (Rat.add_le_add_left (c := point)).mpr (Rat.neg_le_neg h)

/-- **Monotonicity (survival).** A lower survival probability never narrows the
    interval. With `risk_factor = 1 + (1 - surv)·mult` and `mult ≥ 0`, falling
    `surv` raises `(1 - surv)` hence the factor. A calibrator that narrowed the
    band when survival fell would be backwards. -/
theorem survival_never_narrows
    (base surv₁ surv₂ mult : Rat)
    (hbase : 0 ≤ base) (hmult : 0 ≤ mult) (hsurv : surv₁ ≤ surv₂) :
    base * (1 + (1 - surv₂) * mult) ≤ base * (1 + (1 - surv₁) * mult) := by
  apply Rat.mul_le_mul_of_nonneg_left _ hbase
  apply (Rat.add_le_add_left (c := (1 : Rat))).mpr
  apply Rat.mul_le_mul_of_nonneg_right _ hmult
  -- 1 - surv₂ ≤ 1 - surv₁  since  surv₁ ≤ surv₂
  rw [Rat.sub_eq_add_neg, Rat.sub_eq_add_neg]
  exact (Rat.add_le_add_left (c := (1 : Rat))).mpr (Rat.neg_le_neg hsurv)

/-! ## The cap must not distort an honest interval -/

/-- **Cap identity.** Within the cap, capping is the identity. `abs_cap` failed
    exactly here: it bound at every horizon, so it replaced the interval rather
    than bounding it. -/
theorem capSpread_eq_self (spread cap : Rat) (h : spread ≤ cap) :
    cappedSpread spread cap = spread := by
  unfold cappedSpread
  exact ite_eq_left h

/-- The cap is a genuine ceiling. -/
theorem capSpread_le (spread cap : Rat) : cappedSpread spread cap ≤ cap := by
  unfold cappedSpread
  by_cases h : spread ≤ cap
  · rw [ite_eq_left h]; exact h
  · rw [ite_eq_right h]; exact Rat.le_refl (a := cap)

/-- Capping preserves order: a wider honest interval is never reported narrower. -/
theorem capSpread_mono (s₁ s₂ cap : Rat) (h : s₁ ≤ s₂)
    (h1 : s₁ ≤ cap) : cappedSpread s₁ cap ≤ cappedSpread s₂ cap := by
  unfold cappedSpread
  by_cases h2 : s₂ ≤ cap
  · rw [ite_eq_left h1, ite_eq_left h2]; exact h
  · rw [ite_eq_left h1, ite_eq_right h2]; exact h1

/-- **Bounds survive capping.** Even when the cap binds, a non-negative spread
    still yields an interval containing the point forecast. -/
theorem capped_point_within_bounds (point spread cap : Rat)
    (hspread : 0 ≤ spread) (hcap : 0 ≤ cap) :
    lower point (cappedSpread spread cap) ≤ point ∧
    point ≤ upper point (cappedSpread spread cap) := by
  -- The cap must itself be non-negative: when it binds, the spread becomes the
  -- cap, and a negative cap would produce an inverted interval. The real caller
  -- always passes cap = multiple * base_half_width, with both factors >= 0.
  have hnonneg : 0 ≤ cappedSpread spread cap := by
    unfold cappedSpread
    by_cases h2 : spread ≤ cap
    · rw [ite_eq_left h2]; exact hspread
    · rw [ite_eq_right h2]; exact hcap
  exact point_within_bounds point _ hnonneg

/-! ## Negative control: the old `abs_cap`

    The buggy cap was `spread ↦ min spread (|point| / 2)`. For ratio-type
    variables (`current_ratio ≈ 1.6`) the cap bound at every horizon, so raising
    the model's own uncertainty left the reported width unchanged: every
    widening phase was erased. -/

/-- The old cap, faithfully. -/
def oldAbsCap (point spread : Rat) : Rat :=
  cappedSpread spread ((if point < 0 then -point else point) / 2)

/-- **The bug, proved.** Above the cap the old rule returns the cap regardless of
    the spread, so two different spreads -- one genuinely wider than the other --
    produce the identical reported value. No concrete arithmetic is needed: this
    holds for every point, every spread above the cap, and every positive cap.

    Contrast the fixed rule: within the cap it is the identity
    (`capSpread_eq_self`) and it never inverts order (`capSpread_mono`). So the
    replacement is not merely different; it is right where the old rule was
    provably wrong. -/
theorem old_cap_erases_widening (point s₁ s₂ : Rat)
    (h1 : ¬ s₁ ≤ (if point < 0 then -point else point) / 2)
    (h2 : ¬ s₂ ≤ (if point < 0 then -point else point) / 2) :
    oldAbsCap point s₁ = oldAbsCap point s₂ := by
  unfold oldAbsCap cappedSpread
  rw [ite_eq_right h1, ite_eq_right h2]

end Interval
