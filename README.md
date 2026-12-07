<p align="center">
  <img src="assets/homard_logo.png" alt="HOMARD logo" width="240">
</p>

<h1 align="center">HOMARD</h1>

<p align="center">
  <b>Hammering Off-chip Memory via Aggregate power Rail Disclosure</b><br>
  Unprivileged, timer-free DRAM reverse-engineering and data leakage from power telemetry on Arm SoCs.
</p>

<p align="center">
  <a href="https://doi.ieeecomputersociety.org/10.1109/SP68766.2027.00146"><b>IEEE S&amp;P 2027 paper</b></a> ·
  <a href="docs/realTH/README.md"><b>New: unprivileged attack on unmodified OpenSSL</b></a> ·
  <a href="https://equere.fr/homard"><b>Project page</b></a>
</p>

---

## On a Raspberry Pi 5, any desktop user can pull AES key bits off the DRAM power rail

No root. No kernel module. No cache flush. No uncacheable memory. No timer. No probe on the board.
Just the power sensor the firmware already exposes to the default user (group `video`), and an
**unmodified system OpenSSL** decrypting data the attacker sends it.

<table>
<tr>
<td align="center" width="25%"><h2>189 / 240</h2><b>key bits ranked correctly</b><br><sub>chance: 120 · p ≈ 4 × 10⁻²⁰</sub></td>
<td align="center" width="25%"><h2>#1 of 10,000</h2><b>true key vs. random keys</b><br><sub>on both sealed keys, ≈ 9 h of sampling each</sub></td>
<td align="center" width="25%"><h2>5 of 8</h2><b>raw AES key bytes at rank 1</b><br><sub>all 8 in the top 10 of 256</sub></td>
<td align="center" width="25%"><h2>0</h2><b>privileges needed</b><br><sub>uid 1000, group <code>video</code></sub></td>
</tr>
</table>

<sub>67-hour preregistered campaign · OpenSSL 3.5.6 AES-128-GCM · Raspberry Pi 5 (16 GB) · keys sealed from the analysis until scoring · replicated on a second Pi 5 · both preregistered tests established (Holm p = 0.0002)</sub>

**Where each targeted key byte ranks among its 256 candidates** (25,180 observations, one key):

| Key material | Rank of the true byte, one square per byte | At rank 1 |
|---|---|---|
| `rk0[8..15]` = **raw AES key bytes 8–15** | 🟨🟨🟩🟧🟩🟩🟩🟩 | 5 / 8 |
| `rk1[0..6]` | 🟩🟨🟧🟨🟧🟧🟥 | 1 / 7 |
| `rk1[8..15]` | 🟥🟧🟧🟧🟥🟥🟧🟥 | 0 / 8 |
| `rk2[0..6]` | 🟥🟥🟨🟩🟧🟥🟨 | 1 / 7 |

<sub>🟩 rank 1 · 🟨 rank 2–4 · 🟧 rank 5–16 · 🟥 rank 17+ &nbsp;—&nbsp; guessing at random gives a median rank of 128. Here: 7 bytes at rank 1, 13 in the top 4, 22 in the top 16, median rank 5.5.</sub>

**How fast it converges** (bits ranked correctly out of 240; 120 = coin flip):

```text
observations   sampling time   bits correct
         250        0.4 h      132  ██▌
       1,000        1.7 h      152  ██████▌
       5,000        8.7 h      167  █████████▌
      10,000       17.4 h      184  █████████████
      25,180       43.8 h      189  ██████████████
                               120 ┴──────────────────────── 240
```

<sub>The noise of one observation (0.242 mA) equals the ADC's own noise floor (0.250 mA): the on-board sensor is the limit, not the leak. Full figure, per-bit data and all controls: <a href="docs/realTH/README.md"><code>docs/realTH/</code></a>.</sub>

**What the attacker does:** send chosen AAD + ciphertext → read `DDR_VDD2_A` at 354 samples/s
through `/dev/vcio` → correlate. The leak exists because OpenSSL 3.5.6 stores the caller's
AAD/ciphertext **exactly 64 bytes from the AES round keys**
([`include/crypto/modes.h#L132`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/include/crypto/modes.h#L114-L134)),
and the DRAM core rail's current follows the bit flips between two consecutive 64-byte line
transfers. Whenever the victim's working set spills out of the cache, those two lines cross
the DRAM bus back to back and the key leaks.

### Where else HOMARD could work: every candidate gadget we know

A gadget is any code that leaves **attacker-chosen bytes exactly 64 B from secret bytes** and moves
both lines through DRAM. All entries are unprivileged and flush-free. Contrast = rail difference
between two designed inputs with a known key.

**Measured on the rail (secret-bearing)**

| Gadget | Chosen bytes ↔ secret | Evidence | Status |
|---|---|---|---|
| **OpenSSL 3.5.6 AES-128-GCM** | AAD / ciphertext ↔ raw key 8–15, `rk1`, `rk2` | CPA on sealed keys, 2 boards (above) | **works** |
| OpenSSL 3.0.22 AES-128-GCM | AAD ↔ **raw key 0–14**, ciphertext ↔ `rk1` | contrast +0.59 mA; preregistered CPA association met | probably works |
| OpenSSL CMAC (AES) | last message block ↔ subkey `k2` | contrast +0.51 mA | probably works |
| GnuTLS 3.8.9 AES-256-GCM | IV ↔ `rk12` / `rk13` | contrast +0.32 mA | probably works |
| OpenSSL 3.5.6 AES-CCM | tag ↔ raw key 0–7 | contrast +0.24 mA | weak |
| OpenSSL 1.1.1w AES-256-CCM | nonce ↔ `rk13` / `rk14` | contrast +0.28 mA | weak |
| OpenSSL 1.1.1w AES-256-GCM | IV ↔ `rk12` | contrast passes, geometry control not null | attribution weak |
| UMAC-64 (OpenSSH 10.0) | message ↔ `nh_key` | first screen +0.49 mA (post hoc) | not followed up |
| Linux NHPoly1305 (AF_ALG) | message ↔ NH key | first screen +0.40 mA | not followed up |
| GnuTLS AES-256-CBC | IV ↔ `rk12` / `rk13` | inconclusive (noisy) | to redo |
| nettle GCM | IV ↔ raw key | run aborted (thermal) | to redo |

**Physical prerequisites measured, rail not yet tried** (kernel pointers as the secret, ≈ 10 unknown KASLR bits)

| Gadget | Secret ↔ chosen bytes | Measured |
|---|---|---|
| futex wake walk | `futex_q.wake` pointer ↔ user-chosen `bitset` | 8.5 M waiters/s, 2.9 DRAM reads each |
| epoll wake / ready list | `wait_queue_entry.func`, `ffd.file` ↔ user-chosen `event.data` | 17 M entries/s, 6.9 DRAM reads each |
| hrtimer round-robin re-arm | timer callback pointer | ≈ 7 M ops/s, 5.6 DRAM reads each |
| TCP `sock_diag` dump | `sk_prot` pointer ↔ connection 4-tuple | layout confirmed |
| UDP `SO_REUSEADDR` chain | `hash_mix` | rate only |
| Cross-process coupling | G in one process, V in another, same DRAM channel | seen (+5 mA once), placement-dependent |

**Found by source audit only, never run** (29 code bases read; layout derived from the structs)

| Candidate | Why it is a candidate |
|---|---|
| CBC with a peer-chosen IV: GnuTLS, Go `crypto`, wolfSSL, NSS, BearSSL | IV buffer faces the last round keys |
| wolfSSL AES-GCM (Arm assembly build) | GCM state beside the key schedule |
| hostapd / WPA 4-way handshake, message 2/4 | PTK derived per configured PSK, before authentication |
| SMB signing / ksmbd | session key beside peer-controlled message state |
| Linux TPM2 session | session secret beside caller data |
| SQLCipher | per-page re-keying with attacker-influenced page data |
| TLS ≤ 1.2 in OpenSSL 1.1.1w | `server_random` ↔ `write_mac_secret` |

**Same leak with public data on both sides** (proves ordinary code produces the effect): V3D GPU
copy +73 mA · FlatBuffers +35 · NH/NEON +23 · nftables rule blob +12 · io_uring SQE +11 ·
xts-aes-ce +6.6 · NVMe O_DIRECT +3.9 · SysV semaphores +2.7.

**Closed** (no 64 B pair at rest): HMAC-SHA256 in OpenSSL and GnuTLS, libgcrypt GCM/CMAC,
GnuTLS AES-128, OpenSSL 1.1.1w AES-128, OpenSSL keyed BLAKE2, OpenSSL generic CBC.

Details and sources: [`docs/realTH/`](docs/realTH/README.md) §8 and
[`docs/realTH/background/HOMARD_STATUS_SYNTHESIS.md`](docs/realTH/background/HOMARD_STATUS_SYNTHESIS.md).

### What the paper already showed on the Pi 5 (with a controlled gadget)

| Paper result (Raspberry Pi 5) | Value |
|---|---|
| Hamming weight of a fetched cache line, 17 levels | **91.2 %** accuracy (paper) |
| Secret 64-byte block, blind CPA | **63 / 64 bytes** at rank 1 |
| Same, on a **mispredicted Spectre-RSB path** (value never architecturally read) | **63 / 64 bytes** |
| Same, on **uncacheable memory without any flush** | **64 / 64 bytes** |
| Portability to a 2 GB Pi 5 | 47 / 64 at rank 1, all 64 in the top 5 |
| DRAM address mapping recovered from power alone | Pi 5, ZCU102, Jetson TX2 (where row-buffer timing fails) |

**Honest limits.** No full AES key has been recovered in the unprivileged setting yet: the
plain first-order CPA saturates near 79 % of the bits (a key-dependent term the Hamming-distance
model misses). The victim in our harness keeps 32,768 same-key GCM contexts busy so that its lines
leave the cache naturally; we know of no deployed service that does exactly this. Both points, the
full data and the numbers an **EM or shunt probe on VDD2** would need to beat, are in
**[`docs/realTH/`](docs/realTH/README.md)**.

## Perspective: HOMARD + Collide+Power = any memory block, wherever it lives?

HOMARD needs the secret to **leave** the cache. [Collide+Power](https://www.usenix.org/conference/usenixsecurity23/presentation/kogler)
(USENIX Security 2023) leaks data that **stays** in the cache, through the same Hamming-distance
model, but drowns in whole-package power. On the Pi 5, the same unprivileged PMIC interface
exposes the DRAM rails *and* the CPU core rail (`VDD_CORE_A`). Reading both would watch a victim
access on each side of the cache boundary: cache-resident data on the core rail, evicted data on
`DDR_VDD2`. This is **untested**; our only hint is a 20-pair side measurement in which
`1V1_SYS_A` moved with the data (+0.227 ± 0.079 mA). The idea, the experiments that would settle
it and what may stop it are in [`docs/PERSPECTIVE_COLLIDE_POWER.md`](docs/PERSPECTIVE_COLLIDE_POWER.md).

## About this repository

HOMARD shows that the millisecond-resolution power sensors modern Arm SoCs already
expose to userspace are enough to (i) reverse-engineer DRAM address-mapping functions
and (ii) leak the *contents* of memory — with no timer, no performance counter
and no `CAP_SYS_*` capability. This repository holds the measurements behind every
quantitative claim in the paper, the scripts that replay them into the published
figures and tables, the measurement code for all three platforms (AMD ZCU102,
Raspberry Pi 5, NVIDIA Jetson TX2), and the follow-up unprivileged campaign
([`docs/realTH/`](docs/realTH/README.md), code in [`src/pi5/realth/`](src/pi5/realth/)).

- 📄 **Paper:** *HOMARD: Hammering Off-chip Memory via Aggregate power Rail Disclosure*, 2027 IEEE Symposium on Security and Privacy (SP), pp. 2767–2783 — DOI: [10.1109/SP68766.2027.00146](https://doi.ieeecomputersociety.org/10.1109/SP68766.2027.00146)
- 🌐 **Project page:** <https://equere.fr/homard>

## Quick start

No hardware is required to replay the results — a stock Linux laptop with Python 3.8+
and four standard packages is enough.

```bash
python3 -m pip install -r requirements.txt
make check      # verify environment + data integrity   (~5 s)
make figures    # regenerate every figure and table      (~30 s)
```

## Where to go next

| | |
|---|---|
| **Realistic threat model (no flush, no NC memory, unmodified OpenSSL)** | [`docs/realTH/`](docs/realTH/README.md) — results, gadget code links, evidence, probe guidance |
| **Perspective: combining with Collide+Power** | [`docs/PERSPECTIVE_COLLIDE_POWER.md`](docs/PERSPECTIVE_COLLIDE_POWER.md) — open research direction |
| **Full artifact guide** | [`docs/ARTIFACT.md`](docs/ARTIFACT.md) — what each step reproduces, claim-to-figure map |
| **Setup & troubleshooting** | [`INSTALL.md`](INSTALL.md), [`REQUIREMENTS.md`](REQUIREMENTS.md) |
| **Reproduction notes & deviations** | [`docs/REPRODUCTION.md`](docs/REPRODUCTION.md) |
| **Measurement rigs** | [`docs/HARDWARE_SETUP.md`](docs/HARDWARE_SETUP.md) |

## License

- **Code** (`scripts/`, `src/`, build files): MIT — see [`LICENSE`](LICENSE)
- **Data & figures** (`data/`, `figures/`): CC BY 4.0 — see [`LICENSE-data`](LICENSE-data)

## Citation

```bibtex
@INPROCEEDINGS{quere2027homard,
  author    = {Qu{\'e}r{\'e}, Eliott and Chiang, Li-Chung and Fiedler, Carina and Rokicki, Thomas and M{\'e}ndez Real, Maria and Palumbo, Alessandro and Bossuet, Lilian and Salvador, Rub{\'e}n and Gruss, Daniel},
  booktitle = {2027 IEEE Symposium on Security and Privacy (SP)},
  title     = {{HOMARD: Hammering Off-chip Memory via Aggregate power Rail Disclosure}},
  year      = {2027},
  pages     = {2767-2783},
  ISSN      = {2375-1207},
  doi       = {10.1109/SP68766.2027.00146},
  url       = {https://doi.ieeecomputersociety.org/10.1109/SP68766.2027.00146},
  publisher = {IEEE Computer Society},
  address   = {Los Alamitos, CA, USA},
  month     = may
}
```

---

<p align="center">
  <img src="assets/sushi_team_logo.png" alt="SUSHI team" width="90"><br>
  <sub>I'm in the <b>SUSHI</b> team!</sub>
</p>
