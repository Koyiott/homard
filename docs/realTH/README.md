# HOMARD under a realistic threat model (realTH)

**No flush. No uncacheable memory. No kernel module. No timer. No root.**
An unprivileged user reads the DRAM power rail while an *unmodified* OpenSSL decrypts
attacker-chosen inputs, and ranks the bits of the AES round keys far above chance.

This page says what we did, what we measured, and what is still open. Every number
comes from a file in [`evidence/`](evidence/) and can be recomputed with one command
([§10](#10-reproduce-the-numbers-no-hardware-needed)).

## 1. Headline results

Target: **OpenSSL 3.5.6, AES-128-GCM decryption**, system library of Raspberry Pi OS,
called through its public `EVP` API. Board: **Raspberry Pi 5, 16 GB**.

| Result | Value |
|---|---|
| Key-derived bits ranked correctly, one sealed key, 25,180 observations | **189 of 240 (78.8 %)**, chance = 120 |
| Probability of that under chance (binomial) | 4 × 10⁻²⁰ |
| True key among 10,000 random wrong keys | **ranked 1st**, by both statistics, on both keys, already at 5,028 observations |
| Raw AES key bytes 8–15 (= `rk0[8..15]`) | **5 of 8 at rank 1, all 8 in the top 10** of 256 |
| All 30 targeted round-key bytes | 7 at rank 1, 13 in the top 4, 22 in the top 16; median rank 5.5 |
| Preregistered tests on two sealed keys (5,028 observations each) | both **established**, Holm p = 0.0002 |
| Correlation per observation, ρ(d, h) | 0.149 over the campaign (z = 23.5); 0.23 in the earlier 4-session confirmation |
| Replication | 2 boards, 2 kernels, fresh sealed keys in every session |
| Privileges used | uid 1000, group `video` (default desktop user). Nothing else. |

![Convergence and byte ranks](v12_convergence.png)

What is **not** claimed: no full AES key was recovered. The plain first-order CPA stops
improving at about 79 % of the bits ([§6](#6-is-a-full-cpa-key-recovery-possible)).
The victim workload is ours ([§7](#7-what-is-realistic-and-what-is-not)).

## 2. Threat model

The paper's strongest data-recovery results use a kernel module that flushes the cache
(`dc civac`), maps uncacheable memory, or runs a Spectre gadget. Here all of that is removed.

| | Paper gadgets (`src/pi5/homard_gadget.c`) | realTH (this page) |
|---|---|---|
| Victim code | our kernel module | **unmodified OpenSSL 3.5.6**, public API |
| Cache flush on victim lines | yes (`spec_arm=0`) | **none** |
| Uncacheable (Normal-NC) memory | yes (`spec_arm=14`) | **none**, ordinary cacheable heap |
| Why the lines reach DRAM | forced | **natural cache eviction only**: the victim's own working set does not fit in the cache |
| Attacker privilege | loads a module | **uid 1000**, no capability, no `pagemap`, no PMU, no timer |
| Sensor | PMIC rail via `/dev/vcio` | same: `DDR_VDD2_A` via the firmware mailbox, group `video` |
| Attacker input | chooses G | chooses G = the AAD and ciphertext it sends for decryption |
| Secret | block written by the module | **AES round-key bytes** inside the library's own context |

The attacker does three things only:

1. sends chosen AAD and ciphertext to something that decrypts them with AES-GCM;
2. reads the PMIC current of the DRAM core rail about 354 times per second;
3. correlates.

The tag check always fails (the attacker does not know the key), so the victim does the
same work on every call and returns nothing useful. The leak is in the DRAM traffic alone.

Fixed for every campaign since V6 and never relaxed: unmodified library, public inputs,
synthetic keys, no cache maintenance, no kernel change. Out-of-model knobs (flush oracle,
harness prefetch) were run as labelled diagnostics only.

## 3. The gadget

### 3.1 Physics: line64

On this LPDDR4X, the `DDR_VDD2` current depends on the Hamming distance between the same
byte lanes of **two consecutive 64-byte line transfers** on one channel. So a gadget is:
attacker-chosen bytes G sitting exactly 64 B from secret bytes V, both going to or from
DRAM back to back.

### 3.2 Where OpenSSL has it

In OpenSSL 3.5.6 the GCM context ends with a 48-byte buffer `Xn`, and the AES key schedule
starts right after it in the provider context. After each call, `Xn` holds the caller's
AAD and ciphertext bytes, **exactly 64 B before round-key bytes**.

Real code, pinned to the 3.5.6 release commit
([`286ddeaa`](https://github.com/openssl/openssl/tree/openssl-3.5.6), tag `openssl-3.5.6`):

| What | Link |
|---|---|
| `struct gcm128_context`, last field `unsigned char Xn[48]` | [`include/crypto/modes.h#L114-L134`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/include/crypto/modes.h#L114-L134) |
| `PROV_GCM_CTX`: `GCM128_CONTEXT gcm` near the end | [`providers/implementations/include/prov/ciphercommon_gcm.h#L51-L82`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/providers/implementations/include/prov/ciphercommon_gcm.h#L51-L82) |
| `PROV_AES_GCM_CTX`: `base` first, then `AES_KEY ks` (rk0 = the raw key) | [`providers/implementations/ciphers/cipher_aes_gcm.h#L15-L43`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/providers/implementations/ciphers/cipher_aes_gcm.h#L15-L43) |
| A short AAD is XORed into `Xi` (zero before), so `Xi` = raw AAD | [`crypto/modes/gcm128.c#L716-L768`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/crypto/modes/gcm128.c#L716-L768) |
| Decrypt copies `Xi` into `Xn`, then appends each ciphertext byte to `Xn` | [`crypto/modes/gcm128.c#L1410`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/crypto/modes/gcm128.c#L1410), [`#L1433`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/crypto/modes/gcm128.c#L1433) |

Resulting pairing (the worker re-checks it at start-up on every context, see `layout_S`,
`located_S` in each `*.meta.json`):

| Attacker bytes G (30 B, 240 bits) | sit 64 B from V |
|---|---|
| AAD[0..7] | `rk0[8..15]` = **raw key bytes 8–15** |
| AAD[8..14] | `rk1[0..6]` |
| CT[0..7] | `rk1[8..15]` |
| CT[8..14] | `rk2[0..6]` |

The pairing is per struct revision: 3.0.22 pairs AAD with raw key bytes 0–14; 1.1.1w has
no pair for AES-128. The board runs the distribution's build of 3.5.6; the links are the
upstream source of that release.

### 3.3 Our harness (the code we actually ran)

| File | Role |
|---|---|
| [`src/pi5/realth/snr_opt_v10/cpaveh10.c`](../../src/pi5/realth/snr_opt_v10/cpaveh10.c) | the victim worker: a ring of GCM contexts, calls `EVP_DecryptInit_ex` → AAD → ciphertext → `SET_TAG` → `DecryptFinal`. sha256 `b7155c17…` = the file hashed on the board (`evidence/camp12/harness.sha256`) |
| [`src/pi5/realth/cpa_v12/acq11.py`](../../src/pi5/realth/cpa_v12/acq11.py), `vcio10.py` | driver and PMIC sampler (`/dev/vcio` mailbox) |
| [`src/pi5/realth/cpa_v12/run_job12.sh`](../../src/pi5/realth/cpa_v12/run_job12.sh), `campaign12.txt` | the 67-hour campaign job |
| [`src/pi5/realth/cpa_v12/rank12.py`](../../src/pi5/realth/cpa_v12/rank12.py) | the frozen analysis (blind estimate, then scoring) |

## 4. Setup

| Item | Value |
|---|---|
| Board B (campaign V12) | Raspberry Pi 5, **16 GB** LPDDR4X, BCM2712, kernel 6.18.39, cores 1–3 isolated, fanless |
| Board A (replication, V11) | second Raspberry Pi 5, **16 GB**, different kernel, no isolated cores |
| Library | system OpenSSL 3.5.6 (7 Apr 2026), not rebuilt, not patched |
| Sensor | PMIC ADC `DDR_VDD2_A` through the firmware mailbox, ≈ 354 readings/s, 1 LSB = 0.977 mA |
| Rail level under load | 217 mA at 67.5 °C mean |
| Victim | one thread, 2.83 M decrypts/s, 30 B per call |
| Ring | 32,768 contexts under one key, visited round-robin (≈ 39 MB, one revolution = 11.6 ms). Far larger than the caches, so each context is evicted before it is used again. This is the only eviction mechanism. |
| Observation | one random balanced 240-bit G and its complement ¬G; the victim alternates between them every 200 ms; 2 × 3 s sampled; d = I(G) − I(¬G) |
| Time per observation | 6.26 s |
| Predictor (fixed in advance, nothing fitted) | d = s · h, h = 2·HD(V, G) − 240, s > 0 |

The paper's acquisitions sampled this sensor at ≈ 44 Hz. Reading the single channel
straight from the mailbox gives 354 readings/s with the same rights.

## 5. Campaign V12 (2026-11-28 → 2026-12-01)

Preregistered: plan, job, harness and analysis were hashed before launch
([`CPA_V12_PLAN.md`](CPA_V12_PLAN.md), `PLAN_V12.sha256`). The target keys were drawn on
the board at launch and stayed sealed until the blind estimate was hashed
(`COMMIT.txt`). Log of every contact with the board: `RUNLOG.txt`.

- 241 segments run, **0 dropped**, no thermal pause, no throttling.
- Stage 1: two keys (rings S and P) measured in the same rounds, 5,028 observations each (22 h).
- Stage 2: 20,152 more observations on key S (45 h).

### 5.1 Confirmatory tests (stage 1, evaluated once)

| Test | Result | Null | Verdict |
|---|---|---|---|
| C1: bit accuracy pooled over two keys | 340 / 480 = **0.708** | 0.5 (10,000 circular shifts) | **established**, Holm p 0.0002 |
| C2: mean log₂ rank of the true byte, 60 bytes | **3.91** | 6.6 | **established**, Holm p 0.0002 |

### 5.2 All scopes

| Scope | Observations | Bits correct / 240 | Rank-1 bytes / 30 | Top 4 | Top 16 | Median rank | ρ | Slope (µA/bit) |
|---|---|---|---|---|---|---|---|---|
| Key S, stage 1 | 5,028 | 169 (0.704) | 3 | 6 | 15 | 16.5 | 0.149 | 2.29 |
| Key P, stage 1 | 5,028 | 171 (0.713) | 2 | 10 | 17 | 9.5 | 0.172 | 2.54 |
| Key S, stage 2 (fresh inputs) | 20,152 | 184 (0.767) | 8 | 14 | 20 | 5.0 | 0.149 | 2.34 |
| **Key S, all** | **25,180** | **189 (0.788)** | **7** | **13** | **22** | **5.5** | **0.149** | **2.33** |

Chance: 120 bits, 0.12 rank-1 bytes, median rank 128.5.

Ranks of the true byte at N = 25,180 (1 = best of 256):

| V bytes | Faces | Ranks |
|---|---|---|
| `rk0[8..15]` (raw key 8–15) | AAD[0..7] | 2, 2, 1, 10, 1, 1, 1, 1 |
| `rk1[0..6]` | AAD[8..14] | 1, 2, 7, 2, 7, 6, 19 |
| `rk1[8..15]` | CT[0..7] | 79, 13, 7, 5, 102, 45, 5, 60 |
| `rk2[0..6]` | CT[8..14] | 33, 30, 2, 1, 9, 175, 4 |

### 5.3 Signal and noise

| Metric | Value |
|---|---|
| Noise of one observation, σ_d | 0.242 mA (about 0.19–0.31 per segment) |
| ADC white-noise floor for the same window | 0.250 mA → **the measurement is at the sensor floor** |
| Known-key slope (380 control rounds) | 2.60 µA/bit, CI [2.48, 2.70] |
| Known-key contrast, ΔHD ≈ 207 | +0.539 mA |
| Slope on the sealed key | 2.33 µA/bit; AAD half 2.93, ciphertext half 1.69 |
| Per-observation SNR, (s · sd(h) / σ_d)² | ≈ 0.022 (ρ ≈ 0.15) |
| Serial correlation of d | none (ACF1 −0.013) |
| Mean of d (should be 0) | +0.0014 ± 0.0015 mA |
| Wrong keys (10,000) | accuracy 0.499 ± 0.032, best 0.625; true key first |
| Cross-key control (S data scored with key P) | 0.4625 (chance) |

### 5.4 Earlier campaigns the result stands on

| Campaign | Board | What it established |
|---|---|---|
| V6–V8 | B | known-key contrast +0.70 mA; preregistered minimum claim met for OpenSSL 3.0.22 and 3.5.6 GCM |
| V10 | A | ring ≥ 32,768 + in-run alternation: ≈ 5.6× information per hour |
| V11 Gate A | A | key-independent CPA: ρ 0.053 → 0.122, Holm p 0.003 |
| V11 confirmation | B | ρ 0.134 → **0.234** with 3 s windows; efficiency ×1.87 [1.32, 2.83], 4 of 4 sessions |
| V11 Gates B/C | A | no estimator or learned model (linear, MLP, CNN) beat plain Pearson ρ |

Details: [`background/SNR_V11_DETAIL.md`](background/SNR_V11_DETAIL.md),
[`background/CPA_V11_RESULTS.md`](background/CPA_V11_RESULTS.md),
[`background/HOMARD_STATUS_SYNTHESIS.md`](background/HOMARD_STATUS_SYNTHESIS.md).

## 6. Is a full CPA key recovery possible?

**Detection and ranking: yes, without doubt.** With about 9 hours of sampling per key the
true key is first among 10,000 candidates on two keys, and after 44 hours five of the
eight raw-key bytes we target are at rank 1.

**Full recovery with the plain first-order CPA: not reached, and more of the same data will not get there.**

- The equal-leak-per-bit model predicted 0.955 accuracy at 25,180 observations
  (PI [0.925, 0.979], 15–26 rank-1 bytes). We measured 0.788 and 7. The prediction check fails low.
- Accuracy is flat from about 12,500 observations: 0.80, 0.80, 0.79, 0.82, 0.80, 0.78.
- The cause is not noise. Per-bit slopes are heterogeneous (Q = 799 on 239 dof, p ≈ 10⁻⁶¹):
  mean 2.31 µA/bit, spread 2.8 µA/bit, and **51 of 240 bits (21 %) have a negative slope**.
  Those are exactly the wrong bits.
- Exploratory ([`exploratory_bit_pattern.py`](exploratory_bit_pattern.py)): the per-bit
  pattern repeats for the same key on fresh inputs (r = +0.46) but is unrelated between two
  keys (r = −0.02). So it is not a fixed per-lane gain that a profile on another key would
  correct. It is a stable, **key-dependent** term that the model d = s·HD(V, G) leaves out.

Our reading:

| Question | Answer |
|---|---|
| Does the rail carry the key under these conditions? | Yes. |
| Is the sensor the bottleneck? | Yes for speed (σ_d sits on the ADC floor). |
| Is the first-order HD model enough? | No. It saturates near 79 % of the bits. |
| What is left for a full key? | (a) a leakage model with the missing key-dependent term, or (b) the key-schedule redundancy among V (`rk1` and `rk2` are functions of the key; not used here), or (c) a better sensor ([§9](#9-building-on-this-an-em-or-shunt-probe-on-vdd2)). None is tested. |

The analysis never enumerated keys and outputs no key candidate.

## 7. What is realistic and what is not

| Element | Realistic? |
|---|---|
| Unprivileged sensor access (`video` group, default on Raspberry Pi OS) | **Yes** |
| Unmodified library, public API, no flush, cacheable memory | **Yes** |
| Chosen AAD and ciphertext | **Yes**, any service that decrypts what it receives |
| G 64 B from round keys | **Yes**, a property of the OpenSSL 3.5.6 struct layout |
| No thermal pause, 3 s windows, Pearson ρ | **Yes**, attacker-side choices |
| Input alternation every 200 ms with a known switch time | Partly. Attacker-driven in principle; never tested across processes |
| 32,768 contexts under one key, 2.8 M decrypts/s non-stop | **No known real service does this.** It is what makes the lines leave the cache without a flush. Main gap. |
| Quiet board, victim pinned | Harness choice. Board A (no isolated cores) reproduced the effect; background load on GCM is untested |

So the statement is: *given a victim whose working set does not fit in the cache*, the
attack needs nothing privileged and nothing unusual from the library.

A possible way around the working-set requirement, untested: read the CPU core rail as
well, where cache-resident data may leak in the Collide+Power manner. See
[`../PERSPECTIVE_COLLIDE_POWER.md`](../PERSPECTIVE_COLLIDE_POWER.md).

## 8. Available gadgets

All found by reading the library sources and checked at run time. KK = known-key
contrast over a designed pair; CPA = association on random inputs with unseen keys.

| Gadget (chosen bytes ↔ secret bytes, 64 B apart) | Best evidence | Status |
|---|---|---|
| **OpenSSL 3.5.6 AES-128-GCM** (AAD/CT ↔ `rk0[8..15]`, `rk1`, `rk2`) | this page | **works**, 2 boards |
| OpenSSL 3.0.22 AES-128-GCM (AAD ↔ raw key 0–14, CT ↔ `rk1`) | KK +0.59 mA; V8 minimum and stronger claims met | probably works; not yet run with the V12 acquisition |
| OpenSSL CMAC (`last_block` ↔ subkey `k2`), [`cmac.c#L25-L37`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/crypto/cmac/cmac.c#L25-L37) | KK +0.51 mA; +0.30 (d_z 0.82) with the large ring | probably works |
| GnuTLS 3.8.9 AES-256-GCM (IV ↔ `rk12`/`rk13`) | KK +0.32 mA (d_z 0.65) | probably works; ring-size dependent |
| OpenSSL CCM 3.5.6 (tag ↔ raw key 0–7), 1.1.1w AES-256 (nonce ↔ `rk13/14`) | KK +0.24 / +0.28 mA | weak |
| OpenSSL 1.1.1w AES-256-GCM (IV ↔ `rk12`) | KK passes, geometry control not null | attribution weak |
| UMAC-64 (OpenSSH), kernel NHPoly1305 | first screens pass | not followed up |
| HMAC-SHA256 (OpenSSL, GnuTLS); libgcrypt GCM/CMAC; GnuTLS AES-128; OpenSSL AES-128 in 1.1.1w | no pair at rest | closed |

Mechanism-only vehicles (public data on both sides, same no-flush conditions, strict
32-cycle gate passed, geometry control null): V3D GPU copy +73 mA, FlatBuffers +35,
NH/NEON +23, nft rule blob +12, io_uring SQE +11, xts-aes-ce +6.6, NVMe O_DIRECT +3.9,
SysV sem +2.7. They show the line64 effect in ordinary unmodified code.

Kernel pointer walks (futex, epoll, hrtimer, `sock_diag`) reach 7–17 M pairs/s by PMU
count but were never measured on the rail.

Tried and rejected, same access model: more victim threads, random ring order, skipping
`Final`, rate or temperature covariates, other PMIC channels as noise reference,
concurrent ADC readers, and every estimator beyond Pearson ρ.

## 9. Building on this: an EM or shunt probe on VDD2

The on-board ADC is the limit: σ_d equals its white-noise floor. Everything below is what
a faster or quieter probe has to beat. We have **not** tested any external probe.

| Quantity | Value on the PMIC ADC |
|---|---|
| Sample rate / resolution | 354 S/s, 0.977 mA per LSB |
| Per-sample noise | ≈ 5–6 mA |
| Signal: mean rail current per differing bit | 2.3–2.6 µA/bit (AAD half ≈ 2.9, CT half ≈ 1.7) |
| Largest designed contrast (ΔHD ≈ 207) | 0.54 mA on a 217 mA level |
| Charge per bit per pair transfer (earlier fit) | ≈ 1.0–1.4 pC |
| Pair rate | 2.83 M G/V transfers per second |
| Reference clocks in the workload | 200 ms input alternation (2.5 Hz, usable as a lock-in reference); 11.6 ms ring revolution |
| Level drift | 0.8 mA/°C; one unexplained +37 mA step at 71–73 °C in six segments |

Suggested starting points:

1. **Same workload, better sensor.** Run `cpaveh10.c` unchanged and measure VDD2 (current
   shunt, or a near-field probe over the rail's inductor or decoupling capacitors) in
   place of the mailbox ADC. The known-key segments (`kkw_gcm35`, published keys) give a
   0.54 mA square wave at 2.5 Hz to lock onto before any CPA.
2. **Compare on equal terms.** Report σ_d for a 3 s window and the slope in µA/bit; ours
   are 0.242 mA and 2.60 µA/bit. Information per hour scales with (slope/σ_d)².
3. **Resolve single transfers.** The ADC averages 8 × 10⁶ pair transfers per window. A
   probe with MHz bandwidth could look at individual line transfers, which is where the
   missing key-dependent term of §6 can be studied.
4. **Then reduce the ring.** With more SNR, test how small a victim working set still
   leaks: this is the realism gap of §7.

Data to start from without a board: `evidence/camp12/*/*.obs.csv` (one row per
observation: d, the public G, sample counts, level, temperature) and the key files.
The raw per-sample traces (954 MB) are not in the repository; ask us.

## 10. Reproduce the numbers (no hardware needed)

```bash
pip install numpy matplotlib
cd src/pi5/realth/cpa_v12
python3 rank12.py estimate ../../../../docs/realTH/evidence/camp12 --out /tmp/EST.json
python3 rank12.py score    ../../../../docs/realTH/evidence/camp12 --est /tmp/EST.json \
        --keys ../../../../docs/realTH/evidence/camp12 --out /tmp/RESULTS.json
python3 ../../../../docs/realTH/make_figure.py            # redraws v12_convergence.png
python3 ../../../../docs/realTH/exploratory_bit_pattern.py
```

The second command prints the table of §5.2 (about one minute). `EST.json` matches
`evidence/final/EST.json` except for the run-directory name it embeds.

To re-acquire on a Pi 5: build with `snr_opt_v10/build10.sh` (adapt the include paths),
then `run_job12.sh` with `campaign12.txt`. Run one job at a time and stay logged out: an
idle ssh session that polled the board every 3 s doubled σ_d (plan, Amendment 1).

## 11. Files

| Path | Content |
|---|---|
| `evidence/camp12/` | reduced tables of all 241 segments, job, segment log, environment snapshots (process lists removed), key files (synthetic keys), driver metadata |
| `evidence/final/` | final look, 2026-12-07: `EST.json`, `RESULTS.json`, `scored.txt` |
| `evidence/interim/` | interim look, 2026-11-30 (stage 1 complete) |
| `CPA_V12_PLAN.md` | the preregistered plan and Amendment 1 |
| `background/` | V11 results and SNR account, status synthesis of V3–V11, V11 gate outputs |
| `../../src/pi5/realth/` | worker, driver, job, frozen analysis, hashes, `RUNLOG.txt`, `COMMIT.txt` |

Deviations from the plan, all logged in `RUNLOG.txt`: one segment lost to our own polling
session (Amendment 1); the interim look ran 15 h late; the final look was run locally
on the fetched data on 2026-12-07 (the local re-reduction of all 30,984 rows is
byte-identical to the on-board tables). `CPA_V12_RESULTS.md` is not written; this page
is the summary.
