# HOMARD — where we stand (synthesis of V3–V11, written 2026-11-26)

Scope: every rail campaign so far on the two Pi 5 boards. The access model is fixed: uid 1000, unmodified
libraries through their public API, public inputs, PMIC rail through firmware `gencmd`. Root appears only in
offline PMU diagnostics. All keys are synthetic. **Recovered protected V: 0 bits.** Every result is a
mechanism or statistical-association result.

Source documents:
- `CANDIDATE_DISCOVERY*.md` (V3–V7);
- `experiments/crypto_cpa_v7/results/stageC-*/SUMMARY.md`;
- `experiments/crypto_cpa_v8/` (results_v8.json);
- `XCORE_HELPER_V9.md`;
- `SNR_OPT_V10.md`;
- `CPA_V11_RESULTS.md`.

## 1. The physics (settled)

- **The effect: line64.** DDR_VDD2 current depends on the Hamming distance between the same byte lanes of two
  consecutive 64 B line transfers on one channel. κ ≈ 1.0–1.4 pC/bit.
- **Not an effect:** the two halves of one line, adjacent-line prefetch, and ±32 B placements.
- **What a gadget needs:** a chosen public G exactly 64 B from a secret-derived V, in the same lanes. Both lines
  must actually travel to DRAM back to back, at ≳ 10⁶–10⁷ pairs/s.
- **Mechanism-only vehicles** (designed public data in pi-owned objects; strict gate passed, alt geometry
  control null). They prove the physics on unmodified code but carry no secret:
  - nft rule blob +12 mA;
  - V3D GPU copy +73 mA;
  - FlatBuffers +35 mA;
  - NH/NEON +23 mA;
  - io_uring SQE +11 mA;
  - xts-aes-ce, NVMe O_DIRECT, SysV sem, fpctx, pollcopy, libsodium, CMAC, adiantum, gcrypt, inflate-copy.

## 2. Secret-bearing gadgets — verdicts

Evidence levels:

- **KK** = known-key contrast (designed pair, strict gate).
- **CPA** = association with the predicted h(V) on random G, keys unseen by the analysis.

### Works (key-independent CPA established)

**OpenSSL 3.5.6 AES-128-GCM decrypt.** AAD/CT ↔ rk0[8..15], rk1, rk2.

| Campaign | Evidence |
|---|---|
| V6 | KK +0.70 mA |
| V8 | Minimum claim met. Stronger claim failed on the P control. |
| V10 | Ring + in-run alternation, ×5.6 information/s |
| **V11, board A** | ρ_A0 0.05 → ρ_A1 0.12, Holm p 0.003 |
| **V11, board B** | ρ_A1 0.13 → **ρ_A2 0.23**. A2 efficiency 1.87× A1 [1.32, 2.83], confirmed on 4 fresh sessions |

This is the reference gadget. It replicates on two boards and two kernels.

### Probably works (KK confirmed; CPA partial or not yet run with the new acquisition)

| Gadget | Evidence so far | Next step |
|---|---|---|
| OpenSSL 3.0.22 AES-128-GCM (AAD ↔ raw key 0–14, CT ↔ rk1) | KK +0.59 (V7). V8 minimum and stronger claims met. V7 CPA 3/7 criteria (bit accuracy p 0.004, rank 1.25 %) under the old acquisition. V10 contrast half of 3.5.6's. | A1/A2 CPA run (`gcm30`, already planned as V11 secondary) |
| OpenSSL CMAC (last_block ↔ k2) | V6 CMAC96 +0.51 confirmed. V8 minimum claim not met (B control +0.14 unexplained). V10 big ring + alternation detects it (+0.30, d_z 0.82) where the V8 design does not. | A2 known-key + CPA |
| GnuTLS 3.8.9 AES-256-GCM (IV ↔ rk12/13) | V6 confirmed (rate-adjusted). V10 big_a100 +0.32 (d_z 0.65), but huge_a200 falls back to +0.12. | Ring-size check, then A2 |

### Weak / not established

| Gadget | Evidence | Assessment |
|---|---|---|
| OpenSSL CCM, 3.5.6 AES-128 (TAG ↔ raw key 0–7) and 1.1.1w AES-256 (nonce ↔ rk13/14) | KK +0.24 / +0.28 pass. V8 minimum claim not met for ccm35. V10 gain not established. | Small signal, only 64-bit V |
| OpenSSL 1.1.1w AES-256-GCM (IV ↔ rk12) | KK pass, but the AES-128 geometry control is non-null (−0.26). CPA: no evidence at 4000 pairs. | Attribution weak |
| UMAC-64 (OpenSSH), kernel NHPoly1305 (AF_ALG) | V6: UMAC promising (post-hoc), NHPoly gate pass | Not followed up; V10/V11 worker has no vehicle for them |
| GnuTLS AES-256-CBC (IV ↔ rk12/13) | Inconclusive: block noise 4× the others | Needs the A2-style acquisition |
| nettle GCM (IV ↔ raw key) | 8-cycle fail; 32-cycle aborted by the 75 °C stop | Untested properly |

### Does not work (closed)

- **HMAC-SHA256** (OpenSSL 1.1.1w/3.0/3.5, GnuTLS): no at-rest G/V pair, because the hash final cleanses the
  buffer. The measured effect has the wrong sign; it is a design-offset artefact.
- **No ±64 B pair:**
  - libgcrypt GCM/CMAC;
  - OpenSSL generic AES/CBC context (IV 192 B from rk0);
  - OpenSSL 1.1.1w AES-128 GCM/CCM;
  - GnuTLS AES-128;
  - OpenSSL BLAKE2 MAC.
- **System services on the Pi:** no operation combines a caller-chosen G with a private V. Covered: asymmetric,
  PQ and daemon secrets; sshd; redis; WireGuard (small and hot); same-line passengers (predicted null).
- **Kernel leads that failed:**
  - page-table walk (G-only artefact);
  - dcache (hash salted by the parent pointer);
  - mqueue/SysV/wake_q;
  - PTE contents;
  - SUNRPC, kTLS and xfrm keys (zeroised or idle).
- **Harness tricks with no gain** (V10): worker threads, skipping Final, ring order, rate or temperature
  covariates, reference PMIC channels, concurrent ADC readers, short windows, harness prefetch (out of model).
- **Cross-core helper** (V9): it cannot evict the victim's lines. The "helper carries the data" effect has a
  −1 mA artefact.
- **Analysis side** (V11 Gates B/C): no estimator (P1–P5) or learned model (linear, MLP, CNN) beat Pearson ρ.

### Untested on the rail (physical prerequisites measured, field width is the limiter)

- Kernel pointer walks with fixed V, all at 7–17 M pairs/s:
  - futex (2.9 DRAM reads/waiter);
  - epoll-wake (6.9 reads/entry);
  - epoll ready-list;
  - hrtimer round-robin;
  - TCP sock_diag (`sk_prot`).

  Target: about 10 unknown KASLR bits.
- UDP `SO_REUSEADDR` chain (`hash_mix`), measured rate only.
- Cross-requestor coupling (G and V in different processes): seen, but strength depends on co-location. The
  NUMA node oracle now gives control of the channel, but not of the row.

## 3. Methodology (settled by V10–V11)

- **Acquisition:** A2.
  - Ring ≥ 32768 contexts.
  - The two inputs alternate inside one run every 200 ms.
  - 3 s windows; 3–8 s is a plateau.
  - Segments ≤ 15 min, or E4 with a rolling median, because the level drifts 0.8 mA/°C.
  - Thermostat just under the board's plateau.
- **Estimator:** plain Pearson ρ(d, h) with Fisher pooling. Learned models add nothing.
- **Sizing:** E = s²·240/σ²/t, using the known-key slope s and the noise σ. It predicted every comparison's
  direction and was conservative by 1.2–2.2×.
- **Controls to keep:**
  - a key-swap or P ring;
  - a geometry (alt) control;
  - multiple seeds for known-key designs, because of the design offset;
  - circular-shift null;
  - Holm correction.

## 4. Distance to a recovery claim (projection, not tested)

- **Per byte:** under A2, ρ ≈ 0.23 over the 240-bit h. One byte carries ρ·√(8/240) ≈ 0.04.
- **Observations needed:** the V11 plan's rule (N ≈ 3·10⁴ for a reliable rank-1 byte at 0.023) scales with
  1/ρ². That gives about 9·10³ observations, roughly 15–20 h of A2 on board B. All 30 V bytes are ranked from
  the same data.
- **Status:** a projection only. The plan forbids recovery claims, and none has been attempted.
- **The larger gap is victim realism, not SNR.** The gadget works when the victim process keeps 32768 GCM
  contexts under one key and decrypts our chosen AAD/CT at a high rate, alternating on a 200 ms clock. No real
  service on the Pi was found to do that (§2, closed). The next substantive question is whether any real
  deployment shape gives a comparable pair rate.

## 5. Recommended next steps (in order)

1. `gcm30` (OpenSSL 3.0.22) under A2, CPA. This is the second-strongest gadget, and the V11 secondary was never
   run.
2. CMAC (k2) and GnuTLS AES-256-GCM under A2: known-key first (multi-seed), then CPA.
3. A replication of A2 on board A, as soon as toto is back.
4. A victim-realism study: a pair-rate survey of real consumers of OpenSSL GCM (per-record TLS, QUIC, disk
   encryption). Source plus PMU, before any rail run.
5. Optional: a rail screen of a fixed-V kernel pointer walk (epoll-wake), to test the first non-crypto secret.
