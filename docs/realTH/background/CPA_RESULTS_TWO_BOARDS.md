# CPA V11 — Results (gcm35; E5 not acquired; board-B confirmation added)

**Update (2026-11-20 14:20 UTC):** §10 adds the board-B programme (Amendment 2): pilot, exploratory screen, and a
preregistered confirmation on 4 fresh sessions. **Both board-B hypotheses are confirmed** (Gate A replicates; the
screened acquisition A2 is 1.87× [1.32, 2.83] more efficient than A1).

**Status (2026-11-19 17:40 UTC):** primary vehicle gcm35 analysed with the frozen code. The evaluation was
**stopped early** by the operator (Pi switched off): sessions E1–E4 acquired, **E5 missing**, so the confirmatory
final set is E4 only (§8). Data: `experiments/cpa_v11/results/eval-20261119T095108Z/` (checksum-verified against
the Pi); gate outputs in its `analysis/` folder.

Plan: `CPA_V11_PLAN.md` (§1–9 frozen pre-pilot, sha in `experiments/cpa_v11/PLAN_V11_prepilot.sha256`;
Amendments 1 and 1b post-pilot, pre-evaluation). Analysis code frozen 10:00 UTC, before any evaluation data
existed: `experiments/cpa_v11/ANALYSIS_V11.sha256`.

Access model unchanged throughout: uid 1000, unmodified OpenSSL public API, PMIC rail via firmware `gencmd`,
synthetic keys only, no root / pagemap / kernel / PMU estimators (the PMU-derived `v_PMU` column is logged as a
diagnostic and used by no estimator).

---

## 1. Stage 1 — offline reproduction and model checks (no new data; exploratory)

| Check | Result |
|---|---|
| V8 CPA ρ reproduced from raw CSVs (`stage1_11.py`) | max \|Δρ\| = **0** over 18 vehicle/session/ring cells |
| V8 pair differences d: serial structure | ACF1 −0.06…+0.04; n_eff/n 0.72–1.00 (gcm30), 0.86–1.00 (gcm35), 0.96–1.00 (cmac35) → rounds ≈ independent at the round level |
| V8 d SD | 0.98 (gcm30), 0.93 (gcm35), 0.88 (cmac35) mA |
| V10 raw within-run residual ACF1 | 8192-ring block runs **0.29–0.33**; rings ≥ 16k and alternating runs −0.04…+0.07 |
| Quantisation | residual SD 3.66 LSB (1 LSB = 0.977 mA), no empty codes within ±5 of the median → quantisation-aware likelihood **not justified** (plan rule). Note: reported values sit up to 0.24 LSB off the nominal 0.977 mA grid (scale/offset not exactly nominal; unexplained, irrelevant at 3.7 LSB residual SD) |
| Start-of-window artefact | +2…+6 mA on reads 1–6 → 25 ms skip kept |

**V8 exploratory method comparison** (leave-one-session-out, hyper-parameters by inner LOSO; held-out ΔLL in
mnat/obs). All V8 data had been seen before, so this is exploratory only:

| vehicle | P0 | P1 | P2 | P3 | P4 |
|---|---|---|---|---|---|
| gcm30 (s1/s2/s3) | 0.65 / −0.23 / 0.09 | 0.51 / −0.20 / 0.14 | 0.77 / 0.10 / 0.44 | 0.51 / −0.10 / 0.12 | 0.29 / −0.71 / 0.25 |
| gcm35 | 0.40 / 0.47 / 0.17 | 0.36 / 0.49 / 0.05 | 0.23 / 0.49 / 0.12 | 0.35 / 0.55 / 0.00 | −0.02 / 0.09 / 0.47 |
| cmac35 | 0.29 / 0.81 / 0.73 | 0.42 / 0.61 / 0.52 | −0.22 / 0.76 / 0.53 | 0.45 / 0.58 / 0.54 | 0.93 / 0.98 / 0.02 |

No method beats P0 consistently across held-out sessions; differences are a fraction of a mnat/obs, the same
order as session-to-session variation. This set the expectation for Gate B: small or no gains.

## 2. Offline validation of the frozen pipeline (simulated data in the exact acquisition format)

`sim11.py` writes acq11-format CSV/raw files with known truth; `validate11.py` runs the frozen Gate A/B/C code on
them. Files: `experiments/cpa_v11/results/validation/`. Two bugs were found and fixed **before** the freeze (alt-run
level-0 input mistaken for G, which biased the A1 slope 0.57 vs 3.0 true; P4 held-out ρ computed against the wrong
vector).

**Gate A** (R = 1200/1500 layout):

| Scenario | A-noise established | A-assoc established | A-assoc Holm p<0.05 | ρ_A1 circular p<0.05 |
|---|---|---|---|---|
| null (no leakage), 16 runs | 1.00 (true: A1 noise lower by construction) | **0.00** | 0.06 | 0.06 |
| V10-like leakage, 12 runs | 1.00 | 0.50 | 0.67 | 1.00 |
| heterogeneous leakage, 6 runs | 1.00 | 1.00 | — | — |

**Gate B** verdict counts (improved / inconclusive / worse), A1 data:

| Scenario | P1 | P2 | P3 | P4 | P5 |
|---|---|---|---|---|---|
| null, 16 runs | 0/15/1 | 0/14/2 | 0/16/0 | 0/16/0 | 0/6/10 |
| leakage, no true improvement possible, 12 runs | **1**/10/1 | **1**/9/2 | **1**/10/1 | 0/12/0 | 0/6/6 |
| per-byte heterogeneous leakage (P4 should win), 6 runs | 1/4/1 | 1/4/1 | 0/5/1 | **5**/1/0 | 0/3/3 |

A0 data: 0 "improved" for any method in null and no-true-improvement runs.

Reading: with the own-ΔLL > 0 rule (Amendment 1(c)) the false-"improved" rate is 0/16 under the null and
1/12 (8 %) per method when leakage exists but no method can truly help. **A single "improved" verdict for P1–P3
in the evaluation is therefore weak evidence on its own.** P4 has power (5/6) when its structural assumption holds.
P5 (pooled Gaussian on 11 features) is frequently "worse": it over-fits at this N.

**Gate C** (simulated null and V10-like leakage; one run each): no ladder step was kept. In the null run the ridge
L2 beat the E3-selected comparator (P5, which collapsed on the final sessions) with Holm p = 0.03, but its own ΔLL
interval included 0 and it did not beat P0 → rejected by Amendment 1b. Nuisance-only and public-input-only
controls stayed at ≤ 0.4 mnat/obs and −18 mnat/obs respectively.

## 3. Pilot (2 sessions × 64 rounds; feasibility only, key-independent ρ never computed)

`results/pilot-20261119T090548Z/pilot11.json`.

| cond | SD d (mA) | sensor floor | excess | n_eff/n | within-window ACF1 |
|---|---|---|---|---|---|
| A0S (8192, block) | 0.536 | 0.308 | 1.74 | 0.78 | 0.12 |
| A0P | 0.522 | 0.299 | 1.75 | 0.91 | 0.07 |
| A1S (32768, alternating 200 ms) | 0.411 | 0.321 | 1.28 | 0.92 | 0.00 |
| A1P | 0.429 | 0.319 | 1.35 | 0.69 | −0.01 |

- Noise ratio SD(A1)/SD(A0): 0.68 / 0.69 (session p1, S/P), 0.88 / 1.00 (p2). Directionally as V10, but **smaller**:
  the 8192-ring slow wander that dominated V10's A0 (SD 0.84, within-run ACF1 0.33) was largely absent after the
  board's reboot (A0 SD 0.53, ACF1 0.07–0.12). Deviation recorded in Amendment 1.
- Known-key positive control: K1S (alternating) +0.618 mA, 3.11 ± 0.19 µA/bit; K0S (block) +0.444 mA,
  2.23 ± 0.26 µA/bit. V10 reference 2.95 µA/bit.
- Timing: nominal sampled time per observation 1.95–1.98 s vs wall 2.26–2.51 s; thermostat pauses 25–32 % of wall
  time; no throttling flags.
- ADC: no empty codes within ±5 of the mode (values up to 0.24 LSB off the nominal grid, as in V10) → no quantisation likelihood.
- **Budget rule §6.3** → predicted ρ_A0 0.082, ρ_A1 0.103; R_rule = 17,400 rounds; capped at R = 1500.
  **Power of the A-assoc (Δz) test at R = 1500 ≈ 0.13.** A-noise and "ρ_A1 > 0" remain well powered. A
  non-significant A-assoc will be reported as underpowered, not as evidence of no transfer.

## 4. Gate A — does the V10 noise reduction transfer to key-independent data? (confirmatory)

Data: `experiments/cpa_v11/results/eval-20261119T095108Z` (E1–E4; E5 not acquired, see §8). Output:
`…/analysis/gateA.json`, `gateA.log`. Frozen code, default settings (B = K = 10,000). 1,200 observations per condition (A0S, A0P, A1S, A1P;
4 sessions × 300 rounds); 1 A1P observation excluded by E3, no others. No throttling (`throttled=0x0`).

### 4.1 Primary tests (Holm over 2)

| Test | Estimate | 95 % CI (session-stratified block bootstrap) | Holm p | Other criteria | Verdict |
|---|---|---|---|---|---|
| **A-noise** SD(A1)/SD(A0) | **0.482** | [0.461, 0.502] | 0.0002 | < 1 in every session (0.43, 0.43, 0.54, 0.58) | **established** |
| **A-assoc** Δz = atanh ρ_A1 − atanh ρ_A0 | **+0.069** (ρ_A0 0.053 → ρ_A1 0.122) | [+0.021, +0.133] | 0.0027 | ρ_A1 circular-shift p = 5·10⁻⁵; Δz > 0 in 3/4 sessions | **established under the frozen code's rule; see caveat** |

Caveat on A-assoc: the plan says "Δz > 0 in ≥ 4 of 5 sessions". The frozen code implements this as "all
sessions but one" (`need = len(sess) − 1`). With E5 missing, that is 3 of 4 and is met (E1 is the exception,
Δz = −0.011). A literal "≥ 4 sessions" is impossible with 4 sessions, so it could not be met. The pooled test
and both bootstrap criteria are clear-cut; only this secondary consistency criterion depends on the reading.

Per session:

| Session | ρ_A0 | ρ_A1 | Δz | SD A0 (mA) | SD A1 (mA) | ratio |
|---|---|---|---|---|---|---|
| E1 | +0.114 | +0.103 | −0.011 | 0.909 | 0.394 | 0.434 |
| E2 | +0.014 | +0.142 | +0.129 | 0.966 | 0.413 | 0.427 |
| E3 | −0.009 | +0.119 | +0.128 | 0.712 | 0.383 | 0.538 |
| E4 | +0.093 | +0.123 | +0.030 | 0.721 | 0.417 | 0.579 |

### 4.2 Measurement quality

| | A0 (8192, separate blocks) | A1 (32768, alternating 200 ms) |
|---|---|---|
| SD of d, by session | 0.71–0.97 mA | 0.38–0.42 mA |
| sensor floor (from within-window variance) | 0.295 | 0.326 |
| round-level ACF1 / n_eff/n | −0.011 / 0.93 | +0.005 / 0.89 |
| mean d (key-independent bias), n_eff SE | −0.032 ± 0.018 mA | −0.011 ± 0.009 mA |
| slope (µA/bit of h) | 2.60 | **3.04** |
| nominal sampled time / wall time | 4,684 s / 6,025 s | 4,741 s / 5,415 s |
| z² per wall-clock hour | 2.5 | **14.5** (≈ 5.8×) |

- The pilot's low A0 noise (0.53 mA) did not persist. In the evaluation, A0 was back to V10-like levels
  (0.71–0.97 mA), while A1 stayed at 0.38–0.42 mA, a factor that is stable within 0.43–0.58 across sessions.
  The pilot-based power estimate for A-assoc (0.13) was therefore far too pessimistic. The observed Δz (0.069)
  is about 3× the pilot prediction (0.021).
- Rounds are effectively independent for both acquisitions, so n_eff ≈ n. No serial correlation is being
  counted as independent trials.
- Amendment 1 rule: the A1 within-run residual ACF1 is 0.05 (Gate B GLS fit) and the round-level ACF1 is 0.005,
  both well below 0.1. There is no denoising opportunity to report.
- The A1 slope (3.04 µA/bit) on unknown-to-the-analysis, key-independent inputs matches the V10 known-key value
  (2.95) and the pilot positive control (3.11). A0's slope is a little lower (2.60).

### 4.3 Controls

| Control | A0 | A1 | Expected |
|---|---|---|---|
| cross-ring: S-ring d against P-ring h, pooled ρ | +0.021 (pred +0.002, SE 0.021) | −0.006 (pred +0.001, SE 0.021) | ≈ prediction → no cross-talk |
| circular-shift null for ρ | p = 0.0039 one-sided (not a Gate A criterion for A0) | p = 5·10⁻⁵ | — |
| true key's rank among 10,000 random wrong V (pooled ρ) | 52 / 10,001 | 1 / 10,001 | sampled ranking only; see §7 |
| anchor key × session ρ (E1/E2/E3) | S 0.066 / −0.074 / 0.089; P 0.105 / 0.002 / 0.036 | S 0.110 / 0.039 / 0.174; P 0.081 / 0.216 / 0.101 | A1 positive in 6/6 cells, A0 in 5/6 |

Known-key positive control (16 rounds, per session; E4 not run):

| | E1 | E2 | E3 |
|---|---|---|---|
| K1S (alternating), µA/bit (d_z) | 3.47 (1.67) | 2.84 (1.94) | 3.77 (1.81) |
| K0S (block), µA/bit (d_z) | 2.87 (1.02) | 1.87 (0.34) | 1.13 (0.17) |

**Gate A conclusion:** the V10 acquisition does transfer to key-independent measurements. A1 roughly halves the
noise in every session. On the same unseen-to-the-analysis inputs it gives a larger association with the
preregistered predictor, at about 5.8× the information per wall-clock hour. The size of the gain depends on how
bad A0 is on a given day (pilot ratio 0.68–1.0, evaluation 0.43–0.58).

## 5. Gate B — estimators P0–P5 on identical frozen data (confirmatory on E4 only)

Output: `…/analysis/gateB.json`, `gateB.log`. Hyper-parameters chosen on E3; confirmatory numbers on the E4
fresh-key segments (≈ 600 observations per acquisition; E5 missing). ΔLL = held-out log-likelihood of the full
model minus its nuisance-only twin, in mnat per observation.

### 5.1 A1 data

| Method | chosen on E3 | ΔLL | own ΔLL 95 % CI | ρ | cov90 / zvar | ΔLL − P0 [95 % CI] | Holm p | verdict |
|---|---|---|---|---|---|---|---|---|
| P0 Pearson | — | +6.51 | [−3.4, +14.8] | 0.119 | 0.87 / 1.07 | — | — | reference |
| P1 GLS | within-run order 2, AR p = 0 | +3.75 | [−5.8, +10.7] | 0.095 | 0.87 / 1.13 | −2.76 [−8.3, +1.9] | 1 | inconclusive |
| P2 Student-t | as P1, ν = 3 | +1.93 | [−7.9, +8.7] | 0.094 | 0.91 / 0.96 | −4.58 [−10.4, +0.3] | 1 | inconclusive |
| P3 hierarchical | as P1, ν₀ = 10 | +3.28 | [−6.9, +11.7] | 0.095 | 0.89 / 1.06 | −3.23 [−10.1, +3.4] | 1 | inconclusive |
| P4 shared weights | λ = 10⁴, per bit | +5.12 | [−4.8, +13.2] | 0.120 | 0.86 / 1.11 | −1.39 [−5.1, +2.3] | 1 | inconclusive |
| P5 pooled Gaussian | κ = 0 | +6.87 | [−4.7, +19.1] | 0.105 | 0.86 / **2.15** | +0.36 [−6.3, +8.0] | 1 | **worse** (calibration fails, P0 passes) |

Rotation (each session held out in turn, exploratory): P1–P3 are below P0 in 3 of 4 rotations. P4 and P5
are above P0 in 3 of 4 rotations but below on E4.

### 5.2 A0 data

| Method | chosen on E3 | ΔLL | own ΔLL CI | ρ | cov90 / zvar | ΔLL − P0 [CI] | Holm p | verdict |
|---|---|---|---|---|---|---|---|---|
| P0 | — | +2.80 | [−0.04, +5.20] | 0.094 | 0.97 / **0.58** | — | — | reference (miscalibrated) |
| P1 | AR p = 2 | +2.90 | [+0.3, +5.1] | 0.109 | 0.97 / 0.54 | +0.09 [−0.85, +0.96] | 0.88 | inconclusive |
| P2 | p = 2, ν = 30 | +3.38 | [+0.3, +6.0] | 0.110 | 0.96 / 0.58 | +0.57 [−0.49, +1.50] | 0.62 | inconclusive |
| P3 | p = 2, ν₀ = 200 | +3.11 | [+0.2, +5.6] | 0.109 | 0.95 / 0.61 | +0.30 [−0.67, +1.18] | 0.84 | inconclusive |
| P4 | λ = 10⁴, per bit | **+10.74** | [+6.6, +14.6] | 0.084 | 0.96 / 0.61 | **+7.93 [+4.45, +11.38]** | **0.0025** | inconclusive (calibration fails) |
| P5 | κ = 0.9 | +2.22 | [−0.8, +4.7] | 0.078 | 0.99 / 0.95 | −0.59 [−1.36, +0.10] | 0.95 | inconclusive |

A0 calibration fails for every method except P5: zvar is about 0.55–0.61, meaning the predicted noise is too
large. A0 noise on E4 (0.72 mA) was lower than on the profiling sessions E1–E2 (0.91–0.97 mA). This is
session-to-session drift in A0 measurement quality, not a modelling error. Because P0 also fails calibration,
no method can be called "worse" on calibration grounds.

**A0-P4 is the one notable Gate B signal.** Against P0 it has Holm p = 0.0025, its own ΔLL lower bound is above 0,
and its CI excludes 0. It falls short of "improved" only on calibration. It should **not** be read as more key
information:
1. Its correlation with the preregistered h is lower than P0's (0.084 against 0.094).
2. The E1 rotation reverses it, at −21.3 mnat/obs against P0.
3. On A1 data the same method is not better than P0.

A plausible reading is that the per-bit weights partly absorb A0's slow drift structure rather than leakage.
This is an exploratory hypothesis, not tested here.

## 6. Gate C — learned models (confirmatory on E4 only)

Output: `…/analysis/gateC.json`, `gateC.log`. Comparator chosen on E3: A1 P5 (κ = 0), A0 P4.

| Step | A1 ΔLL (ρ) | A0 ΔLL (ρ) | Kept? |
|---|---|---|---|
| L1 scalar (P0) | +6.51 (0.119) | +2.80 (0.094) | reference |
| L2 ridge on 5 ms window bins + unpenalised scalar | +4.09 (0.099), λ = 10⁷ (≈ scalar) | −1.90 (0.015), λ = 10 | no (below comparator and P0) |
| L2 − L1 on E3, the gate for the CNN | +2.07 [−1.06, +4.42] | +3.85 [−1.95, +9.85] | CI includes 0 → **CNN not run** |
| L3 MLP (6 hidden; 79 / 61 params), 5 seeds | +3.0 … +6.3 | −1.2 … +0.5 | no (every seed below the comparator) |

Negative controls (ΔLL mnat/obs, ρ):

| Control | A1 | A0 |
|---|---|---|
| nuisance-only ridge | +0.11 (−0.02) | +1.66 (−0.09) |
| public-input-only ridge | +0.57 (+0.04) | +0.55 (+0.04) |
| label permutation L2 / L3 | −2.08 / −0.50 | −0.93 / +0.43 |
| measurement permutation L2 / L3 | −2.56 / −0.29 | −1.23 / −0.07 |

All controls are within ±2.6 mnat/obs of zero, against +6.5 for the scalar on A1. The ridge chose its strongest
penalty on A1, which effectively collapses it back to the scalar contrast. The temporal shape inside the 2 s window
carries no detectable information beyond the half-period means.

## 7. Method-by-method verdict

| Method | Measurement quality | Cryptographic information (held-out association with h on unseen keys) | Verdict |
|---|---|---|---|
| **A1 acquisition** (vs A0) | noise ×0.48 [0.46, 0.50], every session; white residuals; z²/h ×5.8 | ρ 0.053 → 0.122, Δz +0.069 [+0.021, +0.133] | **improved** (Gate A; consistency criterion 3/4, see §4.1) |
| P1 GLS / AR | within-run φ ≈ 0.05; nothing to whiten | below P0 on A1; +0.09 on A0, n.s. | inconclusive (A1 point estimate worse) |
| P2 Student-t | heavy tails absent (zvar ≈ 1 under Gaussian P0 on A1) | below P0 on A1; n.s. on A0 | inconclusive |
| P3 hierarchical | sessions differ in noise (A0 strongly), but it does not help prediction | n.s. | inconclusive |
| P4 shared weights | — | A1 n.s.; A0 +7.9 mnat/obs over P0 (Holm 0.0025) but with lower ρ and unstable across rotations | inconclusive (A0 signal flagged, not attributed to key information) |
| P5 pooled Gaussian | variance badly miscalibrated on A1 (zvar 2.15) | n.s. | **worse** on A1, inconclusive on A0 |
| L2 linear projection (window) | — | no gain over scalar | not kept |
| L3 small MLP | — | no gain, 5/5 seeds | not kept |
| L4 CNN | — | gated out (no temporal information at L2) | not run |

**Bottom line.** The measurable gain in V11 comes from **acquisition**, not estimation. On unseen keys and
sessions, the simple Pearson contrast on A1 data is as good as anything in P1–P5 or the learned ladder. With one
final session, held-out ΔLL intervals are wide (±9 mnat/obs on A1), so differences under ~5 mnat/obs between
estimators cannot be resolved.

**Wrong-key ranks are sampled rankings.** The true V ranks 1/10,001 (A1) and 52/10,001 (A0) among random V. Each
rank is a statement about this sample of random alternatives only. Neither is a key-recovery result, a bit
recovery or a search-space reduction, and none is claimed.

## 8. Deviations and caveats

1. A0 slow wander was absent after the reboot in the pilot (A0 SD 0.53) but returned in the evaluation (0.71–0.97).
   The budget rule was therefore computed from an unrepresentative pilot: R_rule = 17,400, capped at R = 1500,
   with nominal A-assoc power 0.13. The cap turned out to be sufficient. Amendment 1.
2. **Evaluation stopped early by the operator at 16:18 UTC** (the Pi had to be switched off). E1–E3 are complete.
   E4 has both fresh-key segments but no known-key control. **E5 was not acquired.** Consequences:
   - the confirmatory (final) set is one session (E4) instead of two;
   - "positive in both final sessions" (Gate B) and "better in every final session" (Gate C) were evaluated on
     E4 alone;
   - Gate A has 4 sessions; the per-session consistency rule became 3/4 (§4.1);
   - the analysis code was not changed: `--final E4` was passed explicitly, equivalent to the default
     `E4 E5` with E5 absent.

   The run was checksum-verified against the Pi before power-off.
3. Gate B "improved" also requires the method's own ΔLL lower bound > 0 (Amendment 1(c), adopted pre-evaluation).
4. Gate C steps must beat both P0 and the E3-selected comparator (Amendment 1b).
5. P1 stage (i) (within-run GLS) applies to A1 only. Denoising and self-supervised methods were dropped; the
   re-check confirms A1 residuals are white.
6. Validation showed about an 8 % false-"improved" rate per method for P1–P3 when leakage is present (§2). No
   "improved" verdict occurred, so this does not bite.
7. Calibration criteria failed for every A0 method except P5, because A0's noise level drifts between sessions.

## 9. Exploratory vs confirmatory

- **Confirmatory** (preregistered, frozen code at 10:00 UTC, data acquired afterwards):
  - Gate A primary tests (§4.1);
  - Gate B verdicts (§5 tables);
  - Gate C keep/run decisions and controls (§6).
- **Exploratory:**
  - Stage 1 (§1) and the pilot (§3);
  - the Gate B rotation numbers;
  - the anchor-key table;
  - the interpretation of A0-P4 (§5.2);
  - anything computed after the frozen scripts.
- **Pending (optional):** E5 for a second final session; gcm30 secondary vehicle (2 sessions, frozen methods); CMAC
  was conditional on an interpretable primary and has not been started.

## 10. Board B (board B) — pilot, screen and confirmation (Amendment 2)

Board B = `board B` (custom 6.18.39-x1 kernel, `isolcpus=1,2,3 nohz_full=1,2,3`, fanless). Same access
model (uid 1000, OpenSSL public API, PMIC via `gencmd`), same unchanged V10 worker source (`cpaveh10.c` b7155c17…,
built on the board). Amendment 2 (plan, screen rule, confirmation design and analysis code) was hashed before any
screen or confirmation data existed (`PLAN_V11_amend2.sha256`, `ANALYSIS_V11B.sha256`); the confirmation job and
A2 plans were hashed before launch (`experiments/cpa_v11/CONFIRM_B.sha256`).

### 10.1 Pilot (`results/pilotB-20261119T193507Z`; feasibility only)

Sensor floor 0.47–0.52 mA (higher than board A, 0.30–0.32). A1 pair SD 0.46–0.51 mA, i.e. **A1 sits at the
floor** on this board; A0 0.60–0.68. Thermal pauses ≈ 27 % of wall-clock. Known-key slope 2.35 µA/bit. Consequence:
on board B the remaining levers are window length (more reads per observation) and time lost to pauses, not ring
or alternation settings.

### 10.2 Screen (`results/scrB-20261119T202347Z`, `screen11b.py`; EXPLORATORY)

2 sessions, 4 variants, counterbalanced order; keys of the CPA rows never opened (noise SD only); slope from known-key
rows. Figure of merit zz/h = s²·240/σ²·3600/t (expected CPA z² per wall-clock hour).

| Variant | Window | Thermostat (pause/resume °C) | σ_d (mA) | s (µA/bit) | t/obs (s) | zz/h | vs V0 [95 % CI] |
|---|---|---|---|---|---|---|---|
| V0 = frozen A1 | 1 s | 65.5 / 58 | 0.493 | 2.68 | 3.54 | 7.2 | 1 |
| V1 | 3 s | 65.5 / 58 | 0.223 | 2.66 | 9.63 | 12.7 | 1.77 [1.12, 3.03] |
| V2 | 1 s | 75 / 71 | 0.516 | 3.04 | 2.26 | 13.3 | 1.84 [1.18, 2.88] |
| V3 | 3 s | 75 / 71 | 0.234 | 2.63 | 6.30 | 17.3 | 2.40 [1.53, 4.07] |

Selection rule (Amendment 2 §2.1): largest zz/h, provided ≥ 1.15 × V0 → **A2 := V3** (3 s window, alternation 200 ms,
rings S/P, thermostat 75/71). The two levers are separable: the 3 s window halves σ_d, the 75/71 thermostat
removes pauses. Slopes did not differ between variants.

### 10.3 Confirmation (`results/confB-20261120T074037Z`; CONFIRMATORY)

Four fresh sessions F1–F4 (fresh keys `F<k>-fresh`, `F<k>-w`), each: `eval_gcm35` 150 rounds (frozen A0/A1,
65.5/58), `evalw_gcm35` 68 rounds (A2S/A2P, 75/71; 68 rounds sized from the screen so A2 wall ≈ A1 share of the eval
segment: 851 s vs ≈ 860 s), `kk_gcm35` 24 rounds, `kkw_gcm35` (K1S under A2) 24 rounds; idle 600 s between sessions.
106 files checksum-verified against the Pi; throttled = 0x0; no exclusions; all segments complete.
Frozen code: `gateA11.py` (unchanged) and `confirm11b.py`; outputs in `analysis/gateA.json`, `analysis/confirmB.json`.

**H-B1 — Gate A replication on board B (Holm over 3):**

| Test | Estimate [95 % CI] | p (Holm) | Verdict |
|---|---|---|---|
| A-noise: SD(A1)/SD(A0) | 0.696 [0.647, 0.733]; every session < 1 (0.65–0.74) | 0.0003 | **established** |
| A-assoc: Δz = z(ρ_A1) − z(ρ_A0) | +0.078 [+0.002, +0.165]; ρ_A0 0.057 → ρ_A1 0.134 | 0.023 | **established** (Δz > 0 in 3/4 sessions; F2 −0.079) |

ρ_A1 circular-shift p = 5·10⁻⁵ (A0: 0.029). The noise reduction is smaller than on board A (0.70 vs 0.48) because
A0 is quieter relative to the higher floor here; the association gain is similar (+0.078 vs +0.069). Observed CPA
z² per hour: A0 3.4, A1 21.4 (gateA11 descriptive). In F2, A0 alone showed an unusually high ρ (0.21).

**H-B2 — A2 vs A1 efficiency (Holm over 3):**

| | Known-key slope s (µA/bit) | σ_d (mA) | t/obs, whole segment (s) | E = s²·240/σ²/t per h | ρ (circ p) | Observed CPA z²/h |
|---|---|---|---|---|---|---|
| A1 | 2.77 | 0.478 | 2.85 | 10.1 | 0.134 (5·10⁻⁵) | 22.4 |
| A2 | 2.63 | 0.225 | 6.26 | 19.0 | 0.234 (5·10⁻⁵) | 31.3 |

**Q = E_A2 / E_A1 = 1.87, 95 % CI [1.32, 2.83], one-sided p = 0.00025 (Holm 0.0005) → H-B2 CONFIRMED.**
Decomposition: σ² ratio 4.53 × time ratio 1/2.19 × slope² ratio 0.90. ρ_A2 exceeds ρ_A1 in every session
(F1 0.135 vs 0.090, F2 0.251 vs 0.129, F3 0.336 vs 0.188, F4 0.210 vs 0.128). The observed z²/h ratio (1.40) is
smaller than Q; both are descriptive of the same direction (the observed-z ratio is noisier: one realised key per
unit).

### 10.4 Caveats and deviations (board B)

- **The 75/71 thermostat never engaged.** In all four A2 segments (≈ 14 min each, after the harness cooled the SoC to
  < 50 °C) the temperature plateaued at 70–72 °C with 0 % pauses, below the 79 °C abort. The thermostat gain
  is therefore "no pauses for segments of this length on this fanless board"; longer continuous runs, a warmer room or
  board A were not tested. The A1 eval segments paused 22–27 %.
- Segment order was counterbalanced (F2, F4: A2 first), which the amendment did not fix; no effect on the frozen analysis.
- The confirmation started ≈ 10 h after the screen ended (my completion check did not fire overnight); no data or
  code changed in between.
- A2 differs from A1 in two factors at once (window, thermostat); the screen shows each contributes, the confirmation
  tests only the combination.
- No key- or bit-recovery claim. ρ_A2 ≈ 0.23 per observation still implies a single byte carries ρ·√(8/240) ≈ 0.04.

### 10.5 Methodology recommendation (both boards)

1. Use **A2** (32768 ring, in-run alternation at 200 ms, **3 s windows**, thermostat set just below the board's
   own plateau / abort margin) for key-independent CPA on this vehicle: confirmed ≈ 1.9× the information per
   wall-clock hour of A1, which itself gives ≈ 6× the observed CPA z²/h of A0 on both boards.
2. Keep Pearson ρ on the preregistered h (P0) as the estimator: no Gate B or Gate C method beat it (§5–7).
3. Size runs from known-key slope and noise (E = s²·240/σ²/t): on both boards this predicted the observed CPA z²/h
   within a factor 1.2–2.2 (always conservative) and the direction of every comparison.
4. Window length: 3 s is kept (3–8 s is a plateau, §10.6). Thermal: no pauses even in 30-min A2 runs on board B (§10.6).
   Remaining open step: a board-A replication of A2.

### 10.6 Screen 2 — window length and thermal steady state (`results/scrC-20261120T171602Z`; EXPLORATORY, Amendment 3)

51 files checksum-verified; throttled = 0x0; no pauses anywhere (75/71 thermostat never engaged).

| Variant (A2 settings) | Window | σ_d (mA) | s (µA/bit) | t/obs (s) | zz/h | sd1 / sd2 | vs W3 own s [95 % CI] | vs W3 noise+time only |
|---|---|---|---|---|---|---|---|---|
| W3 | 3 s | 0.238 | 2.62 | 6.26 | 16.8 | 16.0 / 17.6 | 1 | 1 |
| W5 | 5 s | 0.169 | 2.69 | 10.35 | 21.0 | 26.0 / 18.0 | 1.25 [0.75, 2.13] | 1.19 [0.78, 1.86] |
| W8 | 8 s | 0.125 | 2.34 | 16.26 | 18.6 | 17.6 / 19.8 | 1.11 [0.69, 2.07] | 1.38 [0.96, 2.28] |

- **Amendment 3 rule (≥ 15 % over W3 in both sessions): not met by W5 (+2 % in sd2) or W8 (+10 %, +13 %).** Window
  length between 3 and 8 s is a plateau at ≈ 17–21 z²/h; no longer window is put forward for confirmation. σ_d
  still falls slightly faster than √(window) (3→8 s: ×1.90 vs √(8/3) = 1.63), while per-observation overhead is
  already only ≈ 4 %, so little remains to gain there. W3 reproduces the confirmation's A2 (σ 0.238 vs 0.225,
  zz/h 16.8 vs E 19.0).
- **Long continuous A2 run (30 min, 144 rounds, from < 50 °C):** temperature 50 → 65.9 °C in the first 5 min, then
  70–73 °C, still creeping up ≈ 0.5 °C per 5 min at the end; no pause. The mean current level rises with temperature
  by **0.8 mA/°C** (≈ 13 mA over the run), so the fixed-median E4 rule (± 8 mA around the segment median) excluded
  the first 37 rows; their deviation from a rolling median is ≤ 2 mA, i.e. they are clean data. With E4 off,
  σ_d per 5-min block: 0.242, 0.249, 0.257, 0.277, 0.250, 0.281 (pooled 0.260; SE per block ≈ 10 %), at most a weak
  rise with temperature.
- **Methodological consequences:** (a) keep segments ≤ ≈ 15 min, or replace E4's segment median by a rolling median
  for long runs; d itself is a within-run difference and is insensitive to the slow level drift; (b) on this
  fanless board in this room the SoC plateaus near 73 °C under A2, below the 75 °C pause, so A2's advantage over A1 does
  not depend on short segments.
