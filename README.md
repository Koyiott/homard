<p align="center">
  <img src="assets/homard_logo.png" alt="HOMARD logo" width="240">
</p>

<h1 align="center">HOMARD</h1>

<p align="center">
  <b>Hammering Off-chip Memory via Aggregate power Rail Disclosure</b><br>
  Unprivileged, timer-free DRAM reverse-engineering and data leakage from power telemetry on Arm SoCs.
</p>

<p align="center">
  <a href="https://doi.ieeecomputersociety.org/10.1109/SP68766.2027.00146"><b>📄 IEEE S&amp;P 2027 paper</b></a> ·
  <a href="docs/realTH/README.md"><b>🔓 New: unprivileged attack on unmodified OpenSSL</b></a> ·
  <a href="https://equere.fr/homard"><b>🌐 Project page</b></a>
</p>

---

## ⚡ On a Raspberry Pi 5, any desktop user can pull AES key bits off the DRAM power rail

No root. No kernel module. No cache flush. No uncacheable memory. No timer. No probe on the board.
Just the power sensor the firmware already exposes to the default user (group `video`), and an
**unmodified system OpenSSL** decrypting data the attacker sends it.

<p align="center">
  <img src="docs/realTH/v12_convergence.png" alt="Bit accuracy rising with observations; byte ranks of the AES round keys" width="900">
</p>

**Latest result: 67-hour preregistered campaign, keys sealed from the analysis until scoring**
(OpenSSL 3.5.6 AES-128-GCM, Raspberry Pi 5 16 GB, replicated on a second Pi 5):

| | Result | Chance |
|---|---|---|
| Key-derived bits ranked correctly (25,180 observations, one key) | **189 / 240** (p ≈ 4 × 10⁻²⁰) | 120 |
| Rank of the true key among 10,000 random keys | **#1**, on both sealed keys, after ≈ 9 h of sampling each | — |
| Raw AES key bytes 8–15 | **5 of 8 at rank 1**, all 8 in the top 10 / 256 | 0.03 at rank 1 |
| All 30 targeted round-key bytes | **22 in the top 16** of 256, median rank 5.5 | median 128.5 |
| Preregistered ranking tests (two sealed keys) | **both established**, Holm p = 0.0002 | — |
| Measurement noise | at the **ADC floor** (0.242 vs 0.250 mA): the on-board sensor, not the leak, is the limit | — |

**What the attacker does:** send chosen AAD + ciphertext → read `DDR_VDD2_A` at 354 samples/s
through `/dev/vcio` → correlate. The leak exists because OpenSSL 3.5.6 stores the caller's
AAD/ciphertext **exactly 64 bytes from the AES round keys**
([`include/crypto/modes.h#L132`](https://github.com/openssl/openssl/blob/286ddeaac037533bbdce65b3c689e3f7ffebf0f6/include/crypto/modes.h#L114-L134)),
and the DRAM core rail's current follows the bit flips between two consecutive 64-byte line
transfers. Whenever the victim's working set spills out of the cache, those two lines cross
the DRAM bus back to back and the key leaks.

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

## 🔭 Perspective: HOMARD + Collide+Power = any memory block, wherever it lives?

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
