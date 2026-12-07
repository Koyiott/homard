# SNR improvements in V10–V11 — complete account and realism check (2026-11-26)

**Target:** OpenSSL 3.5.6 AES-128-GCM decrypt.

**Every number below is read from a run directory.** The source is named in each section. Ratios and
decompositions marked "computed here" were recomputed from those files for this document.

**Units:**
- **σ** = SD of the per-observation difference d = I(G) − I(¬G), in mA.
- **floor** = the part of σ due to white ADC noise alone. It is computed from the within-window sample variance
  and the sample count.
- **excess** = σ / floor.
- **z²/h** = CPA information per wall-clock hour.

## 1. What is being measured

- **The operation**, from the unmodified library through its public API:
  1. `EVP_DecryptInit_ex(iv)`;
  2. AAD = G[0..14];
  3. CT = G[15..29];
  4. `SET_TAG` (fixed);
  5. `DecryptFinal`. The tag check always fails, so the work per call is data-independent.
- **Where G sits.** After each call the 30 bytes of G are at rest in the context's GHASH buffer, exactly 64 B
  from V = rk0[8..15] ‖ rk1[0..6] ‖ rk1[8..15] ‖ rk2[0..6] (round-key bytes). This is a property of OpenSSL
  3.5.6's struct layout, and the worker checks it at start-up for every context.
- **How the secret enters the current.** The line64 effect means the RAM-rail current depends on HD(G-line,
  V-line) when the two lines are transferred back to back.
- **What is correlated.** Each observation uses a random G and its complement ¬G. The difference d is predicted
  as s·h, with h = 2·HD(V, G) − 240. The test is Pearson ρ(d, h) with the keys hidden from the analysis.
- **The sensor.**
  - PMIC ADC `DDR_VDD2_A`, read through the firmware gencmd on `/dev/vcio` (group video, which the default user
    has).
  - About 354 readings/s, 0.977 mA per LSB.
  - It is the only measurement channel used.

## 2. The three acquisitions

| | A0 (V8 design, baseline) | A1 (V10 result, frozen in V11) | A2 (V11 board-B screen winner) |
|---|---|---|---|
| Ring of contexts (all same key, visited round-robin) | 8192 | 32768 | 32768 |
| Pairing of G / ¬G | two separate runs (blocks), random order | **one run; victim switches G↔¬G every 200 ms** (ABBA or BAAB at random) | same as A1 |
| Sampled time per observation | 2 × 1 s (+ 0.25 s pre-roll per block) | 2 s (+ 0.25 s pre-roll) | **6 s** (+ 0.25 s pre-roll) |
| Thermostat (pause / resume) | 65.5 / 58 °C | 65.5 / 58 °C | **75 / 71 °C** |
| Analysis hygiene | 25 ms skip at window start; E4 level exclusion | same + guard after each switch (≥ 8 ms, = one ring revolution + 6 ms = 17.5 ms) | same |

Measured operating point (board B confirmation, `results/confB-20261120T074037Z`; computed here):

| | A0 | A1 | A2 |
|---|---|---|---|
| Decrypts per second (one core) | 2.91 M | 2.84 M | 2.83 M |
| Ring revolution | 2.8 ms | 11.5 ms | 11.6 ms |
| ADC samples used per observation | 700 | 635 | 1922 |
| Wall time per observation (no pauses) | 2.51 s | 2.26 s | 6.26 s |
| σ (S / P ring) | 0.674 / 0.701 | 0.480 / 0.476 | 0.235 / 0.214 |
| floor | 0.50 | 0.455 | 0.245 |
| excess σ/floor | 1.35–1.40 | 1.05 | ≈ 0.9 |

Board A (`results/eval-20261119T095108Z`):

| | A0 | A1 |
|---|---|---|
| σ | 0.79 / 0.88 | 0.38 / 0.42 |
| floor | 0.29 | 0.33 |
| excess | 2.7–3.0 | 1.2–1.3 |

## 3. Step 1 — A0 → A1: bigger ring + in-run alternation (V10, confirmed on key-independent data in V11)

**What changed.**
- **Ring size.** The victim cycles through 32768 instead of 8192 contexts.
- **Pairing.** It switches between G and ¬G every 200 ms inside one run, instead of running G and ¬G as separate
  blocks.

**Why it helps (measured, mechanism partly open).**
- **Alternation cancels slow noise.** Thermal drift, carry-over between runs and slow level changes are common to
  both inputs within 200 ms, so they cancel in d. In V10 the alternation alone gave ×1.1–1.5, with CIs spanning 1.
- **The bigger ring removes the 8192-ring wander.** The 8192 ring shows a slow level wander (V10:
  within-run ACF1 0.33, cycle-mean SD 1.1–1.8 mA). Rings of ≥ 16k contexts do not show it.
  - **Why the wander exists is not established.**
  - The bigger ring alone in block mode gave ×0.1–1.3.
  - **Only the combination works:** V10 gcm35 J ×3.6, ×4.4 and ×5.6 in three runs.
- **Where the noise ends up.** A1 noise sits essentially at the sensor floor: excess 1.05 on board B, 1.2–1.3 on
  board A.

**Result, key-independent and preregistered (V11 Gate A):**

| Board | σ ratio A1/A0 [95 % CI] | ρ_A0 → ρ_A1 | Δz [95 % CI], Holm p | Sessions with Δz > 0 | Observed z²/h A0 → A1 |
|---|---|---|---|---|---|
| A (board A), E1–E4 | 0.482 [0.461, 0.502] | 0.053 → 0.122 | +0.069 [+0.021, +0.133], 0.0027 | 3/4 | 2.5 → 14.5 (×5.8) |
| B (board B), F1–F4 | 0.696 [0.647, 0.733] | 0.057 → 0.134 | +0.078 [+0.002, +0.165], 0.023 | 3/4 | 3.4 → 21.4 (×6.3) |

- **The noise gain is smaller on board B** because its A0 is less "excess-noisy" (1.4 vs 2.7–3.0). Its ADC floor
  is also higher (0.45–0.50 vs 0.29–0.33 mA).
- **The ρ gain is the same on both boards.** It is the more relevant measure.
- **Controls:**
  - cross-ring ρ (S-ring d against P-ring h) ≈ 0;
  - known-key slope 2.8–3.8 µA/bit, in line with the CPA slope;
  - no throttling;
  - no serial correlation between rounds (n_eff ≈ n).

## 4. Step 2 — A1 → A2: 3 s windows + thermostat 75/71 (V11 board B, Amendment 2)

**Exploratory screen** (`results/scrB-20261119T202347Z`, 2 sessions, keys never opened). The 4 variants were
crossed: window 1 s / 3 s × thermostat 65.5/58 / 75/71.

| Variant | Window | Thermostat | σ | s (µA/bit) | t/obs (s) | zz/h | vs V0 [95 % CI] |
|---|---|---|---|---|---|---|---|
| V0 (= A1) | 1 s | 65.5/58 | 0.493 | 2.68 | 3.54 | 7.2 | 1 |
| V1 | 3 s | 65.5/58 | 0.223 | 2.66 | 9.63 | 12.7 | 1.77 [1.12, 3.03] |
| V2 | 1 s | 75/71 | 0.516 | 3.04 | 2.26 | 13.3 | 1.84 [1.18, 2.88] |
| V3 (→ A2) | 3 s | 75/71 | 0.234 | 2.63 | 6.30 | 17.3 | 2.40 [1.53, 4.07] |

The selection rule, fixed in advance (largest zz/h and ≥ 1.15 × V0), picked V3.

**Confirmation** (`results/confB-20261120T074037Z`). The setup and analysis were all fixed before the data
existed:
- 4 fresh sessions on fresh keys;
- A2 segments of equal wall-clock length to A1's;
- separate known-key segments for each;
- analysis code frozen in `ANALYSIS_V11B.sha256`.

| | s, known-key (µA/bit) | σ | t/obs over whole segment, pauses included (s) | Predicted z²/h | ρ (circular p) | Observed CPA z²/h |
|---|---|---|---|---|---|---|
| A1 | 2.77 | 0.478 | 2.85 | 10.1 | 0.134 (5·10⁻⁵) | 22.4 |
| A2 | 2.63 | 0.225 | 6.26 | 19.0 | 0.234 (5·10⁻⁵) | 31.3 |

- **Q = 1.87 [1.32, 2.83], Holm p = 0.0005: confirmed.**
- **ρ_A2 > ρ_A1 in all 4 sessions:**

  | Session | ρ_A1 | ρ_A2 |
  |---|---|---|
  | F1 | 0.090 | 0.135 |
  | F2 | 0.129 | 0.251 |
  | F3 | 0.188 | 0.336 |
  | F4 | 0.128 | 0.210 |

**Where the 1.87× comes from (computed here from the confirmation data):**

| Factor | Value | Explanation |
|---|---|---|
| Longer window, net of its time cost | **×1.64** | σ² falls ×4.53 while nominal time per observation rises ×2.77 (6.26 / 2.26 s) |
| · of which: more samples per unit time | ×1.09 | the fixed 0.25 s pre-roll is amortised over 6 s instead of 2 s (1922 vs 635 samples, ×3.03) |
| · of which: lower ADC floor per sample | ×1.14 | per-sample variance 12 % lower in the A2 segments; **cause not identified** |
| · of which: excess noise removed | ×1.30 | excess 1.05 → ≈ 0.92; residual slow noise matters less over a longer window |
| No thermal pauses | **×1.26** | A1 lost 22–27 % of wall time to its 65.5 °C pauses (2.85 s vs 2.26 s per observation); A2 never paused |
| Slope difference | ×0.90 | 2.63 vs 2.77 µA/bit; within noise, no reason to expect a real difference |
| **Product** | **≈ 1.86** | matches Q = 1.87 |

**Screen 2** (`results/scrC-20261120T171602Z`, exploratory). Windows of 3 / 5 / 8 s gave zz/h 16.8 / 21.0 /
18.6. That is a plateau: neither longer window beat 3 s by 15 % in both sessions.

## 5. Things tried that did NOT improve SNR (V10, same access model)

| Idea | Result |
|---|---|
| 2–3 victim worker threads | noise ×18, J ×0.03 (harms) |
| Threads on an unrelated key (interference) | J ×0.09 (harms) |
| Ring traversal order descending / random | J ×0.59 / ×0.21 (harms) |
| Skipping `Final` (more ops/s) | ops ×1.33, signal ×0.65–1.31: no gain |
| Shorter windows (0.25–0.75 s) | no gain; 1 s blocks near optimum in block mode |
| Op-rate and temperature covariates | pair SD 0.69 → 0.79 (worse) |
| Reference PMIC channels as noise reference | best \|r\| 0.43, 0.71 needed: no gain |
| 2–3 concurrent ADC readers | still 354 readings/s (firmware serialises): no gain |
| Exciting only the AAD or only the CT half of G | effects additive: no gain |
| Estimators P1–P5 and learned models (linear, MLP, CNN), V11 Gates B/C | none beat Pearson ρ |

Out-of-model diagnostics (**not usable**: they need rights we don't have):
- the flush oracle on the victim's lines (J ×79);
- harness prefetch with layout knowledge (up to J ×7.7).

## 6. Realism check, knob by knob

**Who controls each knob in a real attack?** The attacker is an unprivileged local user who can supply inputs
to a victim that decrypts them. They read the PMIC through gencmd and can run their own copy of the library on
the same board.

| Knob | Who controls it | Realistic? |
|---|---|---|
| PMIC sensor via gencmd (group video) | attacker | **Yes** on Raspberry Pi OS defaults. Rate fixed at ≈ 354/s by firmware. |
| Window length, 25 ms skip, E4, Pearson ρ, Fisher pooling | attacker (analysis) | **Yes.** |
| Chosen input pairs G / ¬G | attacker supplies the input | **Yes**, for a chosen-input setting (attacker-supplied AAD and ciphertext). |
| Slope s from known-key profiling | attacker runs the same library with their own key on the same board | **Yes** (standard profiling assumption). Used only for sizing, not by ρ. |
| No thermal pauses (A2's "thermostat") | **harness self-restriction removed** | **Yes, but it is not a real gain over a realistic attacker.** Pausing at 65.5 °C was our own conservative rule. An attacker would never pause; the board plateaus at 70–73 °C under this load. About 1.26× of the 1.87× is "we stopped handicapping ourselves". |
| Alternation of G/¬G every 200 ms | **victim's** own clock in our harness; the sampler shares the clock | **Partly.** An attacker who drives the victim's input stream could alternate inputs every 200 ms. They would then have to estimate when the victim switches; we know it exactly. The 17.5 ms guard tolerates a few ms of jitter, but this was **never tested** with a separate process. |
| Ring of 32768 contexts under one key, visited round-robin | **victim's workload** | **No real victim known.** This is the main realism gap. A real server keeps one context per connection or key, mostly with different keys. 8192 was already a harness choice (V8). The larger ring is needed to remove the wander. |
| 2.8 M decrypts/s non-stop on one core, 30 B per call | **victim's workload** | **Unlikely.** A real service is bursty and does other work between decryptions; the pair rate would be far lower. |
| Victim pinned to core 2 (isolated core on board B), driver on core 0 | harness | **No** for a real victim. Board A (no isolated cores) reproduced the A0→A1 gain, so isolation is not required. Pinning itself was not varied. |
| Quiet board: one job at a time, nothing else running | experiment discipline | **No.** In V3, heavy DRAM traffic from another core cut a constructed line64 contrast to ≲ 1 mA (partly dilution, partly cancellation by the stressor's own data pattern). Background load was never tested on GCM. |
| G 64 B from round-key bytes at rest | library layout (OpenSSL 3.5.6) | **Yes.** Intrinsic to the library, verified at runtime; holds only for this struct revision (3.0.22 has a different pairing, 1.1.1w none for AES-128). |
| Synthetic keys, known to the experimenter | experiment | Fine for a statistical test. The analysis never sees the key until the preregistered test. |

**Summary of realism.**

- **Measurement-side gains are attacker-realistic but modest:**
  - window length ×1.64;
  - analysis hygiene;
  - the estimator choice (Pearson ρ is already best).
- **The pause removal (×1.26) is real for an attacker,** but it only removes our own handicap.
- **The big step (A0 → A1, about 6× in observed z²/h) depends on two things:**
  - a victim-side workload choice (a huge same-key ring);
  - input alternation with an exactly known switch clock.

  The first has no known real counterpart. The second is plausible but untested across processes.
- **So the established statement is:** under a harness-chosen victim workload, the leakage of OpenSSL 3.5.6 GCM
  is measurable on unseen keys with ρ ≈ 0.23 per observation, on two boards. It is **not** a statement about any
  deployed program.
- **No key recovery has been attempted.** The per-byte projection (ρ ≈ 0.04, about 10⁴ observations) assumes
  this same harness workload.

## 7. What would make it more realistic (proposed, not run)

1. **Separate victim process.** The victim reads inputs from a pipe or socket. The attacker alternates G/¬G
   every 200 ms and estimates the switch time from its own send timestamps. Measure the ρ loss against A2.
2. **Victim not pinned, plus background load:** a second process doing ordinary memory traffic. Measure ρ.
3. **Ring-size sweep under alternation** (1, 64, 1024, 8192, 16384, 32768 contexts) to find how much ring a
   victim needs. One or a few contexts is the realistic case, but then G and V stay in cache and probably never
   reach DRAM.
4. **Pair-rate survey of real OpenSSL GCM users** (TLS records, QUIC packets, disk/file encryption): how many
   cold G/V pair transfers per second a real workload produces.

## 8. Files

| Item | Path |
|---|---|
| V10 | `SNR_OPT_V10.md`, `experiments/snr_opt_v10/results/` |
| V11 board A | `experiments/cpa_v11/results/eval-20261119T095108Z/analysis/` |
| V11 board B: pilot | `experiments/cpa_v11/results/pilotB-20261119T193507Z` |
| V11 board B: screen | `experiments/cpa_v11/results/scrB-20261119T202347Z/screen.json` |
| V11 board B: confirmation | `experiments/cpa_v11/results/confB-20261120T074037Z/analysis/{gateA,confirmB}.json` |
| V11 board B: screen 2 | `experiments/cpa_v11/results/scrC-20261120T171602Z/screen.json` |
| Plan and hashes | `CPA_V11_PLAN.md` (Amendments 1–3); `PLAN_V11_*.sha256`, `ANALYSIS_V11*.sha256`, `CONFIRM_B.sha256` |
