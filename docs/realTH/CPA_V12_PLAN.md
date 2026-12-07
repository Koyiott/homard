# HOMARD V12 — fixed-key CPA ranking test on OpenSSL 3.5.6 GCM under A2: plan

Written 2026-11-28, 18:35–19:20 UTC, **before any campaign data exist**.

- **Before the plan was fixed:** the V11 board-B data (already analysed and reported) were re-read for sizing
  (noise against temperature, slope). A smoke test of the V12 job runner was run on board B (`smoke12`, 5 short
  segments, throw-away keys); it was used only to check file formats, the key sealing and the fetch protocol,
  and is not analysed.
- **Frozen before launch:** this plan, the job file, the harness and the analysis code. Their hashes are in
  `experiments/cpa_v12/PLAN_V12.sha256`.
- Every later change is a dated deviation, listed in `CPA_V12_RESULTS.md`.

Code and data: [`experiments/cpa_v12/`](experiments/cpa_v12/). The V8, V10 and V11 code is not modified. The
worker binary (`cpaveh10_sys`), the driver (`acq11.py`) and the two A2 plans are the V11 files, checked by sha256.

## 1. Question and claims

**Question.** V11 established, on two boards, that the rail difference d correlates with the preregistered
predictor h(V, G) on keys the analysis had not seen (ρ ≈ 0.23 per observation under A2). V12 asks the next
question on the same gadget: with many observations under **one fixed key**, does a classical CPA rank the bits
and bytes of the key-derived bytes V above chance, and does the ranking converge with the number of
observations as the measured signal and noise predict?

**What is claimed if the tests pass.** Ranking statistics only: bit accuracy, byte ranks, their convergence
with N, their agreement with the SNR prediction, for synthetic keys that are sealed from the analysis until the
scoring step, under the harness workload of A2.

**What is not claimed, whatever the outcome.**

- No recovered AES key. The analysis performs no key enumeration, makes no use of the key-schedule redundancy
  among the bytes of V, and outputs no key or key candidate. Ranks are computed against the sealed key in the
  scoring step and reported as statistics.
- No full-key search-space figure.
- Nothing about a deployed program. The victim workload is the harness's (32768 same-key contexts, 2.8 M
  decrypts/s, known 200 ms switch clock); `SNR_V11_DETAIL.md` §6 lists why no real victim is known to behave
  like this. V12 does not change that.

## 2. Fixed access model

Unchanged from V6–V11: uid 1000; the unmodified system library through its public API; public inputs; the
DDR_VDD2_A current read through the firmware gencmd on `/dev/vcio` (group `video`); no root, no pagemap, no
kernel change, no cache maintenance, no PMU-based estimator. The worker's own-thread PMU columns are logged as
diagnostics and used by nothing. All keys are synthetic.

## 3. Board, vehicle, predictor, operating point

| Item | Value |
|---|---|
| Board | board B, (Pi 5, 6.18.39-x1, `isolcpus=1,2,3`), fanless; one job at a time |
| Vehicle | **gcm35**: system OpenSSL 3.5.6, EVP aes-128-gcm decrypt; G = AAD[0..14] ‖ CT[0..14] (240 bits); V = rk0[8..15] ‖ rk1[0..6] ‖ rk1[8..15] ‖ rk2[0..6] |
| Acquisition | **A2 exactly as confirmed in V11 §10.3**: ring of 32768 contexts, G/¬G alternating every 200 ms inside one run (ABBA/BAAB at random), 0.25 s pre-roll + 2 × 3 s sampled, thermostat pause 75 °C / resume 71 °C, abort above 79 °C, driver on CPU 0, victim on CPU 2 |
| Segment | one worker process, started after the SoC has cooled below 50 °C, ≈ 14.2 min of acquisition (the V11 confirmation segment: 136 runs) |
| Rail | PMIC `DDR_VDD2_A`, ≈ 354 reads/s, 1 LSB = 0.977 mA |

**Preregistered predictor (fixed, no fitted parameter).** h(V, G) = 2·HD(V, G) − 240 and d = I(G) − I(¬G) =
s·h(V, G) with **s > 0** (line64 model; sign and size from known-key contrasts since V6).

**Why cool-start segments and not one continuous run.** In the existing A2 data (V11 confirmation and the
30-min run), σ_d is 0.20–0.24 mA below 71 °C and 0.28–0.32 mA above (n = 144, so only indicative). A continuous
run sits at 72–75 °C. Cool-start segments cost ≈ 3.5 min of cooling per 14.2 min of data (t ≈ 7.8 s per
observation instead of 6.26 s) but keep the noise of the confirmed operating point. On these figures the
cool-start option gives 5–40 % more information per hour (hot-state σ_d 0.26–0.30 mA), with large uncertainty;
it is also the only one that has been confirmed, and it keeps the frozen ±8 mA level rule (E4) valid.

## 4. Campaign design

### 4.1 Keys and inputs

- **Target key pair (K_S, K_P): one pair for the whole campaign.** The worker seed is
  sha256("HOMARD-V12-KEY|V12-target-‹nonce›"), where the nonce is 16 bytes read from `/dev/urandom` **on the
  board when the job starts**. The label is kept in `target_label.sealed` (mode 0600) in the run directory and is
  written to no log. The keys therefore do not exist when this plan and the analysis are frozen, and they stay
  on the board until the scoring step (§5).
- **Known-key control keys:** one published label per control segment, `V12-kk-T‹nn›`. The known-key design
  writes key-dependent inputs, so it never uses the target key.
- **Public inputs:** per round, the driver draws G uniformly among balanced 240-bit strings from its own RNG,
  seeded with sha256("HOMARD-V12-IN|camp12|‹session›|‹segment›|‹plan›"). All seeds are fixed by this plan and are
  independent of the target key. In a stage-1 round both rings receive the same pair (G, ¬G).

### 4.2 Sessions, segments, stages

A **session** is 1 known-key segment (`kkw_gcm35`: K1S, 24 runs) followed by 15 target segments.

| Stage | Sessions | Target segments | Plan | Runs per segment | Observations |
|---|---|---|---|---|---|
| 1 | T01–T05 | 75 | `evalw_gcm35` (A2S and A2P in every round, Williams order) | 68 rounds × 2 rings | **5,100 on K_S and 5,100 on K_P** |
| 2 | T06–T15 | 150 | `a2s_gcm35` (A2S only) | 136 rounds | **20,400 more on K_S → 25,500** |
| closing | T16 | — | `kkw_gcm35` | 24 | known-key only |

Total: 30,600 target runs and 16 × 24 known-key runs. The job file is `campaign12.txt` (from `mkjob12.py`); the
marker `STAGE1_DONE` is written after the last stage-1 segment. Stage 2 follows without waiting.

**Why two rings first, then one.** Stage 1 gives two independent keys measured in the same rounds (replication
across keys, and each ring is the other's wrong-key control), in the exact two-ring plan that V11 confirmed.
Stage 2 puts the remaining budget on one key so that the convergence of the ranking is observed up to
N = 25,500 on K_S.

**Reading the earlier sizing note.** The note that motivated V12 quoted results "per observation count" with
6.3 s per observation. An observation is one run on one ring, so its 10,000 → 30,000 observations are this
plan's 10,200 → 30,600 runs; they are split as above (5,100 per key in stage 1, 25,500 on K_S at the end). The
note's time (17–18 h, 52 h) left out the cool-down between segments; with it the plan needs ≈ 23 h for stage 1
and ≈ 68 h in total (§10).

## 5. Data handling, sealing, contacts with the board

- **Reduction on the board.** After each segment the job runs `reduce12.py` (numpy only), which turns the CSV and
  raw samples into `‹segment›.obs.csv`: one row per run with d, the public G, sample counts, level, temperature.
  It reads no key file. It reproduces the observation of the frozen V11 loader exactly (checked on 1,120 existing
  A2 rows: maximum difference 0; exclusion flags identical on 832 rows).
- **Nothing is read from the board while a segment is being measured.** `fetch12.sh` opens one ssh session
  that sleeps on the board until the job is cooling between two segments, takes a lock that holds the job (at
  most 120 s), streams a tar, and releases. Every use is logged in `contacts.log`.
- **Permitted contacts:**
  1. a launch check (one `cat progress.txt`) during the first known-key segment;
  2. one blind fetch after the first target segment, to check sample counts and noise before leaving the job
     alone (no key, no association);
  3. the interim look (§7): one fetch of the reduced tables, then, after the estimate is hashed, one fetch of
     the target key file;
  4. optional later blind or scored looks through the same protocol, each logged;
  5. the complete fetch after the job has ended (sha256-verified).

  Any other contact is a deviation.
- **Order of the scoring step.** `rank12.py estimate` reads only reduced tables and writes `EST.json`: per-bit
  statistics, the implied bit vector, noise, the known-key slope and the accuracy they predict. Its sha256 is
  appended to `experiments/cpa_v12/COMMIT.txt` with the time. Only then is the key file fetched. `rank12.py
  score` recomputes the estimate and refuses to run if it differs from the hashed file.
- After the interim look the analyst has held the target key while stage 2 is still being acquired. This cannot
  influence stage 2: the inputs' seeds, the job and the analysis are fixed, and the job takes no input.

## 6. Analysis (`rank12.py`, frozen)

### 6.1 What enters

- **Segments.** A target segment is used if the driver ended normally (rc = 0), the throttle flags read 0x0
  after it, the `openssl version` line of its environment snapshot equals that of the first segment, and its
  table has every run. Otherwise it is dropped whole and reported. Dropped segments are not re-run.
- **Runs** (rules of V11 §4, applied per segment and condition):
  - first 25 ms of the window dropped; samples straddling a switch, or within max(8 ms, one ring revolution +
    6 ms) after one, dropped;
  - E1: fewer than 4 samples on a member, or fewer than 60 % of the segment's median sample count;
  - E4: run mean more than 8 mA from the segment's median level;
  - E3: d more than 8 robust SD from the segment median.
- A (segment, ring) unit with fewer than 20 usable runs is dropped.
- **Scopes:** S/stage1, P/stage1 (5,100 each), S/stage2 (the 20,400 stage-2 observations alone), S/all (25,500).

### 6.2 Estimators (no fitted parameter)

d and the ±1-coded bits of G are centred within each (segment, ring) unit; sums run over all units.

- **Bit statistic.** c_b = Σ_i d_i·γ_ib, with γ_ib = +1 if bit b of G_i is 1, −1 otherwise. Under d = s·h with
  s > 0: c_b > 0 predicts V_b = 0 and c_b < 0 predicts V_b = 1. **Bit accuracy** = share of the 240 bits
  predicted correctly.
- **Byte statistic (classical CPA).** For byte j and each of the 256 values k, ρ_j(k) is the Pearson
  correlation between d and the byte-wise predictor h_j(k, G) = Σ over the 8 bits of byte j of γ_ib·(1 − 2k_b).
  **Rank of the true byte** = 1 + number of k with ρ_j(k) > ρ_j(true). Reported: number of bytes of rank 1
  (of 30), of rank ≤ 4 and ≤ 16, median rank, **mean log₂ rank**.
- Because h is a sum of independent bits, the byte ranking is a function of the eight bit statistics; a byte is
  rank 1 essentially when its 8 bits are all predicted correctly. The bit accuracy is therefore the primary
  quantity and the byte figures are derived from it.

### 6.3 Stage-1 confirmatory tests (5,100 observations per key; Holm over the two, α = 0.05)

Null distribution for both: d is circularly shifted against G inside every unit (shift drawn uniformly, at
least 10 rounds from 0), K = 10,000 replicates, the two keys shifted independently.

- **C1 — bit ranking.** Pooled bit accuracy over the two keys (480 bits) exceeds its shift null (one-sided).
  **Established** if p_Holm < 0.05 **and** each key alone has accuracy > 0.5 with shift-null p < 0.05.
- **C2 — byte ranking.** The mean log₂ rank of the true byte over the 60 bytes is below its shift null
  (one-sided). **Established** if p_Holm < 0.05.

Reported next to them: exact binomial tail probabilities (480 bits at ½; rank-1 count at 1/256), the largest
accuracy seen in the null, per-key values.

These two tests are evaluated **once**, on the stage-1 data, whenever those data are analysed. Nothing in
stage 2 is a hypothesis test of association.

### 6.4 Prediction check (stage 1 and stage 2; verdict "consistent" or "not consistent")

The first-order model gives the per-bit z score z = s·√(N − units) / √(σ_d² − s²) and the accuracy Φ(z), with

- σ_d = the blind noise (root mean within-unit variance of d);
- s = **the known-key slope of this campaign's own control segments** (K1S: mean d / mean ΔHD over the 16
  segments), with a bootstrap over control rounds.

The 95 % prediction interval combines the bootstrap of s with binomial sampling over 240 bits (rank-1 count:
Binomial(30, Φ(z)⁸)). It is computed in the blind step and hashed with the estimate. **P1:** the observed
accuracy of each scope lies inside its interval.

Stated in advance: in the V11 confirmation the known-key slope (2.63 µA/bit, chord over |ΔHD| ≈ 210) was lower
than the slope seen on random inputs (3.47 µA/bit, CI [2.29, 4.66], 544 observations). If that difference is
real, P1 will fail on the high side; this would be reported as "ranking better than the known-key slope
predicts" together with the slope measured on the campaign's own random-input data, not as a failure of C1/C2.

**Forecast before any data** (σ_d 0.225–0.26 mA):

| Slope assumed | Bit accuracy at 5,100 | Rank-1 bytes at 5,100 (of 30) | Bit accuracy at 25,500 | Rank-1 bytes at 25,500 |
|---|---|---|---|---|
| 2.63 µA/bit (V11 known-key) | 0.76–0.80 | 3.5–5 | 0.946–0.968 | 19–23 |
| 3.47 µA/bit (V11 random-input) | 0.83–0.86 | 6.5–9 | 0.983–0.993 | 26–28 |
| 2.29 µA/bit (lower CI) | 0.73–0.77 | 2.5–3.5 | 0.920–0.948 | 15–20 |

### 6.5 Stage 2 (descriptive, with one replication figure)

- S/all at N = 25,500: bit accuracy, byte ranks, mean log₂ rank, each with its P1 interval.
- **Convergence:** the same statistics on the first N observations in acquisition order, for N = 250, 500,
  1,000, 1,500, 2,000, 3,000, 4,000, 5,000, 7,500, 10,000, …, 25,000, against the predicted curve; and over 200
  random subsets of each size (mean and 5–95 % range). Subsets close to the full size overlap heavily, so their
  range understates the uncertainty there; this is descriptive.
- **Replication on fresh inputs:** S/stage2 alone (20,400 observations acquired after the stage-1 data, same
  key), with its shift-null p.

### 6.6 Controls

- **Circular-shift null** (§6.3) for every scope.
- **Wrong keys:** 10,000 random AES keys mapped to their V′; accuracy and mean log₂ rank of the estimate against
  them (expected 0.5 and ≈ 6.6), and the position of the true key among them. A sampled ranking only.
- **Cross-key:** ring-S data scored with V_P and ring-P data with V_S (expected: chance, up to the bit agreement
  between the two keys, which is reported); ρ against the other ring's h compared with ρ_own·corr(h_S, h_P).
- **Mean of d:** a key-independent balanced design predicts 0.
- **Serial correlation:** ACF of d at lags 1–10 within segments.

### 6.7 Descriptive

Pearson ρ(d, h) and slope per scope and per session; per-bit slope estimates and their homogeneity (χ² against a
common slope; means by byte, by bit position in the byte, by round-key region, by AAD / CT half); noise, level,
temperature, pause fraction and exclusions per segment; known-key slope per session; drift over the campaign.

Balanced inputs make the ±1-coded bits of G pairwise correlated at −1/239, so the marginal slope of bit b is
expected to be s·(1 + (1 − σ_b·Σσ)/239), with σ_b = 1 − 2V_b. The homogeneity test divides by this factor. The
effect on the bit decision is a threshold offset of |Σσ|/240 ≈ 6 % of s and is left uncorrected.

### 6.8 Wording

- C1 and C2 established → "the CPA ranks key-derived bits and bytes above chance on two sealed keys at 5,100
  observations each".
- C1 established, P1 consistent → "… at the rate predicted from the known-key slope and the noise".
- Byte counts are always reported with their chance level (30/256 ≈ 0.12 rank-1 bytes per key).
- Never: "key recovered", a number of "recovered" bits, or an enumeration effort.

## 7. Interim look and stop rules

- **When.** Once `STAGE1_DONE` exists. The job does not wait for it.
- **What.** `interim12.sh`: the frozen analysis on the tables present at that moment (stage 1 complete; stage-2
  segments already finished are included in the S/stage2 and S/all scopes, which are descriptive): blind estimate
  → hash → key fetch → score.
- **Stop rules** (the job is stopped at the next segment boundary by creating the `STOP` file):
  1. *Futility:* the unadjusted shift-null p of the pooled bit accuracy is ≥ 0.05.
  2. *Quality:* stage-1 σ_d (mean of the two rings) above 0.40 mA, or more than 20 % of the target segments run so
     far dropped, or any throttle flag after a segment.
  3. The operator needs the board. Completed segments are kept; the reached N is reported.
- Otherwise stage 2 runs to the end of the job. Looks at stage-2 data before the end are allowed through the
  §5 protocol and change nothing in the job.

## 8. Integrity and deviations

- One job on the board; no other login activity is started by us during it.
- uid 1000 cannot stop the system's daily timers (apt, logrotate, man-db, fstrim); the campaign crosses them
  several times. Runs they disturb are covered by E1/E3/E4; nothing else is done about them.
- If the system library is upgraded during the campaign, later segments are dropped by the §6.1 rule.
- A segment that aborts (worker instability, layout check, temperature above 79 °C) is dropped; five failures in
  a row end the job.
- Board lost before the end: completed segments are kept and analysed as far as they go; stage-1 tests need the
  `STAGE1_DONE` marker, otherwise they are reported as "stage 1 incomplete" with the N reached.
- The complete run is fetched after the job and verified by sha256; the on-board reduced tables are compared
  with a local reduction of the raw files, and every target key file must hold the same key pair.

## 9. Validation of the frozen analysis on simulated campaigns

`sim12.py` writes campaigns in the reduced format with known truth; `validate12.py` runs the frozen `rank12.py`
on them (`experiments/cpa_v12/results/validation/validation12.json`).

Stage-1 size (75 segments, 5,100 observations per key) unless stated; K = 2,000 shifts per run.

| Scenario | Runs | C1 established | C2 established | Pooled bit accuracy, mean [min, max] | Rank-1 bytes of 60, mean | Accuracy inside the P1 interval (S / P) |
|---|---|---|---|---|---|---|
| null (s = 0) | 200 | 0.5 % | 3.5 % | 0.497 [0.440, 0.558] | 0.24 | 0.95 / 0.95 |
| null, AR(1) 0.3 noise | 200 | 0 % | 3.0 % | 0.499 [0.435, 0.548] | 0.20 | 0.94 / 0.95 |
| null, 1 % ±5 mA glitches | 200 | 0 % | 3.5 % | 0.499 [0.419, 0.569] | 0.20 | 0.96 / 0.94 |
| null, AR + glitches | 200 | 1.0 % | 5.0 % | 0.501 [0.435, 0.560] | 0.24 | 0.93 / 0.94 |
| model (s = 2.63 µA/bit, σ = 0.225 mA) | 60 | 100 % | 100 % | 0.798 [0.765, 0.825] | 10.0 | 0.97 / 1.00 |
| higher slope (3.4 µA/bit) | 30 | 100 % | 100 % | 0.852 [0.815, 0.902] | 16.3 | 0.97 / 0.90 |
| per-bit slopes with 50 % spread | 30 | 100 % | 100 % | 0.773 [0.727, 0.825] | 7.8 | 0.93 / 0.90 |
| stress (σ = 0.27, AR, glitches, 6 failed segments) | 30 | 100 % | 100 % | 0.738 [0.704, 0.767] | 5.1 | 0.93 / 1.00 |
| weak signal (1.0 µA/bit) | 30 | 100 % | 100 % | 0.623 [0.579, 0.677] | 1.5 | 1.00 / 0.93 |

- **False positives.** Over the 800 null runs, C1 was established in 3 (0.4 %) and C2 in 30 (3.75 %); the
  unadjusted p was below 0.05 in 5.4 % (C1) and 5.9 % (C2). A separate Monte Carlo of the per-key shift test
  (1,200 runs each) gave 4.0 % with white noise and 3.7 % with AR(1) 0.3 noise.
- **Power.** Both tests pass in every non-null run, including a slope 2.6 times smaller than measured.
- **Full two-stage campaigns** (8 runs at 2.63 µA/bit, 4 at 3.4): S at N = 25,500 gives bit accuracy 0.968
  (predicted 0.968) with 22.9 rank-1 bytes [18, 26], and 0.990 (predicted 0.990) with 27.2 [24, 29].
- **Prediction interval.** It contains the observed accuracy in 87–100 % of runs per scenario. With a 50 % spread
  of per-bit slopes the accuracy falls about 2 points below the prediction, and the homogeneity test flags it in
  about half of the runs.
- **Real-data check of sign and bit order** (data already unblinded by V11, exploratory): on the 8 A2 units of the
  V11 confirmation (8 keys × 68 observations) the V12 bit estimator gets 1055 of 1920 bits right (0.5495,
  z = +4.3); the model predicts ≈ 0.55 at 68 observations per key.

## 10. Budget

| Item | Value |
|---|---|
| Target segment | 136 runs × 6.26 s = 14.2 min, plus ≈ 3.5 min cooling → ≈ 17.6 min |
| Known-key segment | 24 runs = 2.5 min, plus cooling |
| Stage 1 | 75 target + 5 control segments ≈ 22.5 h |
| Stage 2 | 150 target + 11 control segments ≈ 45 h |
| Total | ≈ 68 h |
| Raw data | ≈ 1.5 GB on the board |

## 11. Files

| Item | Path |
|---|---|
| Plan and hashes | `CPA_V12_PLAN.md`; `experiments/cpa_v12/PLAN_V12.sha256` |
| Job | `campaign12.txt` (`mkjob12.py`), `run_job12.sh`, plans `evalw_gcm35`, `a2s_gcm35`, `kkw_gcm35` |
| Unchanged V11 files | `acq11.py`, `v10lib.py`, `vcio10.py`; worker `~/homard-v10/cpaveh10_sys` (sha 9c8ef047…) |
| Reduction, fetch | `reduce12.py`, `fetch12.sh` |
| Analysis | `rank12.py` (`estimate`, `score`); `interim12.sh` runs a whole look; `COMMIT.txt` holds the estimate hashes |
| Validation | `sim12.py`, `validate12.py`, `results/validation/` |
| Board | `~/homard-v12/results/camp12-‹UTC›/` |

## Amendment 1 — contact protocol and exclusion E5 (2026-11-28, 19:50 UTC)

Written after two blind looks at reduced tables (noise, sample counts, level, known-key slope). No key file has
been fetched and no association with a key has been computed.

**What the first-window check showed.** The frozen `fetch12.sh` kept one ssh session on the board, polling every
3 s for the cooling flag, from 19:19:34 to 19:29:57. That covers the last three quarters of target segment
T01/a01.

| Segment | Contact during measurement | σ_d by quarter, ring S (mA) | σ_d by quarter, ring P (mA) | Per-sample SD (mA) |
|---|---|---|---|---|
| T01/a01 | waiting session from the 2nd quarter on | 0.22, 0.48, 0.50, 0.48 | 0.18, 0.58, 0.45, 0.42 | 5.2 → 6.5 |
| T01/a02 | none after its first 40 s | 0.21, 0.16, 0.20, 0.24 | 0.31, 0.25, 0.32, 0.28 | — |

The waiting session doubled the noise of d. Sample counts, level and timing were unaffected. Without it the
noise is in the V11 range (segment values 0.19–0.29 mA there; 0.20 and 0.29 mA in T01/a02).

**Changes.**

1. **No process of ours stays on the board while a segment is measured.** `fetch12.sh` is now one-shot: it
   checks once whether the job is cooling between two segments (or has ended); if so it fetches under the lock,
   otherwise it leaves at once and reports the start line of the running segment. `interim12.sh` waits on the
   analysis host until that segment's end (runs × 6.27 s + 3 s, + 25 s) and tries again. This replaces the
   "one ssh session that sleeps on the board" of §5; the list of permitted contacts is unchanged.
2. **Exclusion E5.** A run whose span [end − wall time, end] overlaps a logged contact with the board, padded by
   10 s on each side, is excluded. The rule uses contact times only, never measured values, and applies to every
   contact, past and future, whatever it was for. Contacts are logged in `experiments/cpa_v12/contacts12.txt`
   (written by `fetch12.sh`; the first two lines were entered by hand from the logs). The list used by an
   estimate is stored inside `EST.json` and is the one used for scoring.
3. **Contacts so far and their effect:**
   - 19:12:25–19:12:32, launch check: 4 runs of the known-key segment T01/k excluded;
   - 19:19:34–19:29:57, the waiting session: 101 of the 136 runs of T01/a01 excluded; the 18 and 17 runs left per
     ring are below the 20-run minimum of §6.1, so **T01/a01 drops out**;
   - 19:33:13–19:33:15, a test of the new fetch on the smoke run (it should not have touched the board at that
     time): 5 runs at the start of T01/a02 excluded;
   - 19:48:20–19:48:21, blind fetch in the cooling window after T01/a02: no run affected.
4. **Consequence for stage 1:** at most 74 target segments, 5,032 observations per key, minus the 5 runs above.
   Tests, thresholds and stop rules are unchanged.
5. **Code.** `rank12.py` (E5 and the contact list in the estimate), `fetch12.sh`, `interim12.sh`, `blind12.py`
   (per-quarter noise) changed; `nextwin12.py` new. The frozen originals are kept as `rank12_v0_frozen.py`,
   `fetch12_v0_frozen.sh`, `interim12_v0_frozen.sh`. Hashes in `experiments/cpa_v12/PLAN_V12_amend1.sha256`.
   The scenarios null (200 runs), model (60) and full (8) of §9 were re-run with the amended `rank12.py`
   (`results/validation_amend1/`): results identical to the frozen validation, as expected (no contact in
   simulated data).
6. **Timing measured on the first two cycles:** 1,024 s per target segment (852 s of acquisition + 172 s of
   cooling). Stage 1 should end near 16:50 UTC on 2026-11-29 and the job near 12:20 UTC on 2026-12-01 (≈ 65 h).

**Noted, not acted on.** The known-key segment T01/k has σ_d 0.30 mA on its 20 retained runs, against 0.15–0.21
in the four V11 control segments, with no contact during those runs. It was the first segment after a long idle
period. Known-key segments feed only the slope used by P1.
