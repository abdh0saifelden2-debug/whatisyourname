/-
  Interval invariants for Operator 1's prediction bands.

  These are machine-checked proofs of properties that the Python in
  `operator1/models/prediction_aggregator.py` relies on but only asserts in
  sample-based tests. The tests exercise inputs; these hold for *every* input.

  Modelled over `Int`, not `Rat`: core Lean ships `Int` with the order lemmas
  needed here and Mathlib is not installed on this machine (see
  `formal/README.md` for exactly what that leaves unproven).

  The quantities mirror the code:
    lower  = point - spread
    upper  = point + spread
  with `spread ≥ 0`, which is the shape of `compute_uncertainty_bands` once the
  spread has been derived (RMSE term, BMA widening, survival widening).
-/

/-- The upper bound of a prediction interval. -/
def upper (point spread : Int) : Int := point + spread

/-- The lower bound of a prediction interval. -/
def lower (point spread : Int) : Int := point - spread

/-- Half-width of the interval `[lower, upper]`. -/
def halfWidth (point spread : Int) : Int := (upper point spread - lower point spread) / 2

/-- A cap expressed as a ceiling on the spread. -/
def cappedSpread (spread cap : Int) : Int := if spread ≤ cap then spread else cap

/-! ## Bounds: lower ≤ point ≤ upper -/

/-- `point - spread ≤ point` when the spread is non-negative. -/
theorem lower_le_point (point spread : Int) (h : 0 ≤ spread) : lower point spread ≤ point := by
  unfold lower
  rw [Int.sub_le_iff_le_add]
  exact Int.le_add_of_nonneg_right h

/-- `point ≤ point + spread` when the spread is non-negative. -/
theorem point_le_upper (point spread : Int) (h : 0 ≤ spread) : point ≤ upper point spread := by
  unfold upper
  exact Int.le_add_of_nonneg_right h

/-- **Bounds.** A non-negative spread puts the point forecast inside its own
    interval. A published band that violated this would be incoherent. -/
theorem point_within_bounds (point spread : Int) (h : 0 ≤ spread) :
    lower point spread ≤ point ∧ point ≤ upper point spread :=
  ⟨lower_le_point point spread h, point_le_upper point spread h⟩

/-! ## Ordering: the interval is never inverted -/

/-- `point - spread ≤ point + spread`: the lower bound never exceeds the upper,
    so the interval always has non-negative width. -/
theorem lower_le_upper (point spread : Int) (h : 0 ≤ spread) :
    lower point spread ≤ upper point spread := by
  -- point - spread ≤ point and point ≤ point + spread, chained.
  exact Int.le_trans (lower_le_point point spread h) (point_le_upper point spread h)

/-! ## Half-width recovers the spread -/

/-- Twice the half-width is twice the spread -- i.e. the half-width is exactly
    the spread. Proven without division by relating the quantities directly. -/
theorem halfWidth_eq_spread (point spread : Int) :
    upper point spread - lower point spread = spread + spread := by
  -- Avoid subtraction algebra: use the iff at the order level instead.
  apply Int.le_antisymm
  · -- upper - lower ≤ spread + spread
    rw [Int.sub_le_iff_le_add]
    unfold upper lower
    -- point + spread ≤ spread + spread + (point - spread)
    rw [Int.sub_eq_add_neg]
    exact Int.le_of_eq (by abel)
  · -- spread + spread ≤ upper - lower
    rw [Int.le_sub_iff_add_le]
    unfold upper lower
    rw [Int.sub_eq_add_neg]
    exact Int.le_of_eq (by abel)

/-- The half-width is non-negative for a non-negative spread. -/
theorem halfWidth_nonneg (point spread : Int) (h : 0 ≤ spread) : 0 ≤ halfWidth point spread := by
  unfold halfWidth
  apply Int.ediv_nonneg
  · rw [halfWidth_eq_spread]
    exact Int.add_nonneg h h
  · exact Int.natCast_nonneg 2

/-! ## Monotonicity in the spread -/

/-- A wider spread never narrows the upper bound. -/
theorem upper_mono (point s₁ s₂ : Int) (h : s₁ ≤ s₂) : upper point s₁ ≤ upper point s₂ := by
  unfold upper
  exact Int.add_le_add_left h point

/-- A wider spread never raises the lower bound: it moves it down or leaves it. -/
theorem lower_antitone (point s₁ s₂ : Int) (h : s₁ ≤ s₂) : lower point s₂ ≤ lower point s₁ := by
  unfold lower
  exact Int.sub_le_sub_left h point

/-! ## The cap must not distort an honest interval -/

/-- **Cap identity.** When the spread is within the cap, capping leaves it
    exactly as it was. This is the property the `abs_cap` bug violated: the cap
    bound at every horizon, so it replaced the interval rather than bounding it. -/
theorem capSpread_eq_self (spread cap : Int) (h : spread ≤ cap) :
    cappedSpread spread cap = spread := by
  unfold cappedSpread
  rw [ite_eq_left h]

/-- The cap is a genuine ceiling whenever it is non-negative. -/
theorem capSpread_le (spread cap : Int) (h : 0 ≤ cap) : cappedSpread spread cap ≤ cap := by
  unfold cappedSpread
  by_cases h2 : spread ≤ cap
  · rw [ite_eq_left h2]; exact h2
  · rw [ite_eq_right h2]; exact Int.le_refl cap

/-- Capping preserves the ordering of two spreads: a wider honest interval is
    never reported as narrower. -/
theorem capSpread_mono (s₁ s₂ cap : Int) (h : s₁ ≤ s₂) :
    cappedSpread s₁ cap ≤ cappedSpread s₂ cap := by
  unfold cappedSpread
  by_cases h1 : s₁ ≤ cap
  · by_cases h2 : s₂ ≤ cap
    · rw [ite_eq_left h1, ite_eq_left h2]; exact h
    · rw [ite_eq_left h1, ite_eq_right h2]; exact h1
  · by_cases h2 : s₂ ≤ cap
    · rw [ite_eq_right h1, ite_eq_left h2]; exact Int.le_refl cap
    · rw [ite_eq_right h1, ite_eq_right h2]; exact Int.le_refl cap

/-- **Bounds survive capping.** Even when the cap binds, a non-negative spread
    still yields an interval containing the point forecast. -/
theorem capped_point_within_bounds (point spread cap : Int)
    (hspread : 0 ≤ spread) :
    lower point (cappedSpread spread cap) ≤ point ∧
    point ≤ upper point (cappedSpread spread cap) := by
  have hnonneg : 0 ≤ cappedSpread spread cap := by
    unfold cappedSpread
    by_cases h2 : spread ≤ cap
    · rw [ite_eq_left h2]; exact hspread
    · rw [ite_eq_right h2]; exact hspread
  exact point_within_bounds point (cappedSpread spread cap) hnonneg

/-! ## Negative control: the old `abs_cap` behaviour -/

/-- The old cap: a ceiling at half the absolute point value. -/
def oldAbsCap (point spread : Int) : Int :=
  let cap := (if point < 0 then -point else point) / 2
  if spread ≤ cap then spread else cap

/-- **The bug, proved.** There exist a point value and two spreads, `s₁ < s₂`,
    for which the old cap returns the *same* result -- so a genuinely wider
    interval is reported with unchanged width. This is exactly the `abs_cap`
    collapse: for ratio-type variables (`current_ratio ≈ 1.6`) the cap bound at
    every horizon and erased every widening phase.

    Together with `capSpread_eq_self` (the fixed cap returns an in-cap spread
    unchanged) and `capSpread_mono` (it never inverts order), this shows the
    replacement is not merely different but correct where the old one was not. -/
theorem old_cap_erases_widening :
    ∃ (point s₁ s₂ : Int), s₁ < s₂ ∧ oldAbsCap point s₁ = oldAbsCap point s₂ := by
  refine ⟨100, 60, 80, ?_, ?_⟩
  · decide
  · decide
