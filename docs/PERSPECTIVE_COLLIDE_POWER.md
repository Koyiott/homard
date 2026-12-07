# Perspective: HOMARD + Collide+Power

**Status: a research direction, not a result.** Nothing on this page has been demonstrated
except where a number is given with its source. We write it down so others can test it.

## The idea in one paragraph

HOMARD only sees data when it crosses the DRAM bus, so the victim's lines must miss the
cache. That is the hard part: cache misses on a secret are difficult to obtain without a
flush ([`realTH/`](realTH/README.md) §7). Collide+Power
([Kogler et al., USENIX Security 2023](https://www.usenix.org/conference/usenixsecurity23/presentation/kogler))
shows the mirror image on x86: data that **stays inside the CPU** leaks through the
Hamming distance between attacker and victim values colliding in the shared memory
hierarchy, read from a software power interface. The two attacks use the same leakage
model on two sides of the cache boundary. On the Raspberry Pi 5 the *same unprivileged
interface* exposes rails for both sides. Combined, they would cover a memory block
wherever it currently lives: in the cache, on the bus, or in DRAM.

## Same model, two datapaths

| | HOMARD-DATA | Collide+Power |
|---|---|---|
| Leakage | HD(G, V) between two consecutive 64 B line transfers | HD between attacker and victim values in shared CPU components |
| Where the collision happens | off-chip, on the DRAM bus | on-chip, in the cache hierarchy |
| Needs the secret to | **leave** the cache | **stay** in the cache |
| Sensor | dedicated DRAM rail (`DDR_VDD2_A`) | whole-package power (RAPL), or throttling |
| Strength | a rail that isolates one load: 2.6 µA/bit visible at 354 S/s | no cache miss needed, attacker brings its own data to the victim |
| Weakness | needs cache misses on the secret | tiny signal inside total CPU power: 4.82 bit/h for the MDS-style variant, impractical for the Meltdown-style one (figures from the paper's abstract) |

Each one is weak exactly where the other is strong.

## Why the Pi 5 is the right place to try

The PMIC ADC read through `/dev/vcio` (group `video`) is not limited to the DRAM rails.
The same call returns, among others:

| Rail | Load | Would carry |
|---|---|---|
| `DDR_VDD2_A` | DRAM core array | HD of consecutive line transfers — **demonstrated** (paper, realTH) |
| `DDR_VDDQ_A` | DRAM I/O | Hamming weight of the transferred line — **demonstrated** (paper) |
| `VDD_CORE_A` | CPU cores, caches | on-chip collisions, Collide+Power style — **not measured** |
| `0V8_SW_A`, `1V1_SYS_A`, … | other SoC and board loads | unknown |

So one unprivileged process can, in principle, watch the cache side and the DRAM side of
the same victim access. Collide+Power had one aggregate number for the whole package; here
the hierarchy is split across separate rails.

## The one hint we already have

During an earlier SNR study we interleaved reads of other PMIC channels with `DDR_VDD2_A`
while the OpenSSL GCM victim alternated between two known inputs of opposite Hamming
distance to the key (20 pairs, exploratory, meant as a noise-reference test):

| Channel | Difference between the two inputs (mA) |
|---|---|
| `1V1_SYS_A` | **+0.227 ± 0.079** |
| `VDD_CORE_A` | −2.22 ± 1.13 (2 standard errors: borderline) |
| `0V8_SW_A` | +0.025 ± 0.121 |
| `DDR_VDDQ_A` | −0.021 ± 0.036 |

`1V1_SYS_A` is not data-free, and `VDD_CORE_A` is borderline. Twenty pairs prove nothing,
and we have not checked which loads `1V1_SYS` supplies. But the other rails were never
looked at as *signal*, only as noise references. That is the gap.

## What would have to be shown

1. **On-chip HD leakage exists on the Cortex-A76.** Port Collide+Power's basic experiment:
   keep a victim value V and an attacker value G resident in the same cache set, alternate
   G / ¬G, read `VDD_CORE_A`. Expected signature: a difference that follows HD(G, V) and
   vanishes when G and V stop colliding.
2. **A leakage map by cache level.** Run the realTH worker unchanged and sweep the ring from
   1 context (always in L1) to 32,768 (always in DRAM), reading `VDD_CORE_A` and
   `DDR_VDD2_A` in alternation. Prediction of the combined picture: the signal moves from
   the core rail to the DRAM rail as the ring grows, and never disappears from both.
3. **A joint distinguisher.** The paper already templates two rails jointly (VDD2 + VDDQ).
   Add the core rail and correlate against one HD model per datapath.
4. **The realistic victim.** One GCM context, hot in L1/L2: the case where HOMARD alone
   sees nothing. If step 1 holds, this is where the combination pays off.

## What may stop it

- **The sensor is shared.** The firmware serialises ADC reads at ≈ 354 per second in total,
  so every extra rail divides the samples per rail.
- **The core rail is noisy.** It carries all CPU activity; the DRAM rail is far quieter.
  Collide+Power needed hours per bit on x86 for this reason.
- **Private L2.** On the Pi 5, a helper on another core could not evict or disturb the
  victim's L2 lines (our cross-core study). An attacker-driven collision may only be available in
  the shared L3, or on the same core.
- **It may simply not leak.** Whether the A76 hierarchy has a measurable HD term on
  `VDD_CORE_A` is an open question.

## Why it matters

If it holds, the placement requirement of HOMARD-DATA ("the secret must be evicted") and
the rate limit of Collide+Power ("the signal drowns in package power") are both relaxed by
the same observation: a board that exposes one rail per power domain exposes the memory
hierarchy level by level. An EM or shunt probe ([`realTH/`](realTH/README.md) §9) on the
core and DRAM rails at once would be the fastest way to settle it.
