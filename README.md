<p align="center">
  <img src="assets/homard_logo.png" alt="HOMARD logo" width="240">
</p>

<h1 align="center">HOMARD</h1>

<p align="center">
  <b>Hammering Off-chip Memory via Aggregate power Rail Disclosure</b><br>
  Unprivileged, timer-free DRAM reverse-engineering and data leakage from power telemetry on Arm SoCs.
</p>

---

HOMARD shows that the millisecond-resolution power sensors modern Arm SoCs already
expose to userspace are enough to (i) reverse-engineer DRAM address-mapping functions
and (ii) leak the *contents* of a memory block — with no timer, no performance counter
and no `CAP_SYS_*` capability. This repository holds the measurements behind every
quantitative claim in the paper, the scripts that replay them into the published
figures and tables, and the measurement code for all three platforms (AMD ZCU102,
Raspberry Pi 5, NVIDIA Jetson TX2).

- 📄 **Read the paper:** *HOMARD: Hammering Off-chip Memory via Aggregate power Rail Disclosure*, 2027 IEEE Symposium on Security and Privacy (SP), pp. 2767–2783 — DOI: [10.1109/SP68766.2027.00146](https://doi.ieeecomputersociety.org/10.1109/SP68766.2027.00146)
- 🌐 **Learn more:** <https://equere.fr/homard>

## New: the attack without flush, without uncacheable memory, without a kernel module

The paper's data-recovery gadgets run in a kernel module. Since then we removed every
privileged ingredient. The attacker is an ordinary user (uid 1000, group `video`) who
sends chosen AAD and ciphertext to an **unmodified OpenSSL 3.5.6 AES-128-GCM** and reads
the DRAM rail. The victim's lines reach DRAM through natural cache eviction only.

Measured on a Raspberry Pi 5 (16 GB), keys sealed from the analysis, preregistered:

| | |
|---|---|
| Key-derived bits ranked correctly (one key, 25,180 observations) | **189 / 240**, chance 120, p ≈ 4 × 10⁻²⁰ |
| True key among 10,000 wrong keys | **1st**, on two keys, after ≈ 9 h of sampling each |
| Raw AES key bytes 8–15 | **5 of 8 at rank 1**, all in the top 10 of 256 |
| Preregistered ranking tests, two sealed keys | both established, Holm p = 0.0002 |
| Replicated | on a second Pi 5 with another kernel |

No full key is recovered yet: the plain first-order CPA saturates near 79 % of the bits,
and the on-board ADC (354 S/s, ≈ 1 mA LSB) is the measurement limit. The reduced data of
the whole 67-hour campaign, the code and the numbers an external EM or shunt probe on
VDD2 has to beat are in **[`docs/realTH/`](docs/realTH/README.md)**.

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
