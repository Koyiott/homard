#!/usr/bin/env python3
"""HOMARD V12 simulator: writes a campaign directory in the exact reduced format (job.txt, segments.tsv, env
snapshots, *.obs.csv, a target key file) with KNOWN truth, so that rank12.py can be validated before any real
campaign data exist.

    sim12.py OUT --seed 1 [--s 2.63e-3] [--sigma 0.225] [--segs1 75] [--segs2 150] [--cv 0.0] [--ar 0.0]
             [--offset-sd 0.02] [--outliers 0.0] [--fail 0]

d = sum_b s_b * x_b(V_ring, G) + segment offset + noise;  s_b = s * (1 + cv * N(0,1)) (per-bit heterogeneity);
noise AR(1) with coefficient --ar; --outliers = fraction of rows hit by a +-5 mA glitch; --fail N marks N random
stage-1 segments as failed (rc=1).  kk segments: d = s * dhd + noise.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "crypto_cpa_v8"))
import analyze8 as a8  # noqa: E402
from reduce12 import COLS  # noqa: E402

NB = 240


def balanced(rng, n):
    G = np.zeros((n, NB), np.uint8)
    for i in range(n):
        G[i, rng.permutation(NB)[:NB // 2]] = 1
    return G


def noise(rng, n, sigma, ar):
    e = rng.normal(0, sigma, n)
    if ar:
        for i in range(1, n):
            e[i] = ar * e[i - 1] + math_sqrt(1 - ar * ar) * e[i]
    return e


def math_sqrt(x):
    return float(np.sqrt(x))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--s", type=float, default=2.63e-3)
    ap.add_argument("--sigma", type=float, default=0.225)
    ap.add_argument("--segs1", type=int, default=75)
    ap.add_argument("--segs2", type=int, default=150)
    ap.add_argument("--per-session", type=int, default=15)
    ap.add_argument("--cv", type=float, default=0.0)
    ap.add_argument("--ar", type=float, default=0.0)
    ap.add_argument("--offset-sd", type=float, default=0.02)
    ap.add_argument("--outliers", type=float, default=0.0)
    ap.add_argument("--fail", type=int, default=0)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    os.makedirs(a.out, exist_ok=True)
    KS, KP = rng.bytes(16), rng.bytes(16)
    V = {"S": a8.partner("gcm35", KS), "P": a8.partner("gcm35", KP)}
    vb = {r: np.unpackbits(np.frombuffer(V[r], dtype=np.uint8)) for r in V}
    sb = {r: a.s * (1 + a.cv * rng.normal(size=NB)) for r in V}
    job, segs = [], []
    nsess = (a.segs1 + a.segs2 + a.per_session - 1) // a.per_session
    k = 0
    for si in range(nsess):
        sess = f"T{si + 1:02d}"
        if k == a.segs1 and a.segs2:
            job.append("mark STAGE1_DONE")
        job.append(f"acq sys kkw_gcm35 24 {sess} k V12-kk-{sess} 75 71")
        for j in range(a.per_session):
            if k >= a.segs1 + a.segs2:
                break
            if k == a.segs1 and j:
                job.append("mark STAGE1_DONE")
            plan, rounds = ("evalw_gcm35", 68) if k < a.segs1 else ("a2s_gcm35", 136)
            job.append(f"acq sys {plan} {rounds} {sess} a{j + 1:02d} @TARGET 75 71")
            k += 1
    if not a.segs2:
        job.append("mark STAGE1_DONE")
    open(os.path.join(a.out, "job.txt"), "w").write("\n".join(job) + "\n")
    failed = set(rng.choice(a.segs1, size=a.fail, replace=False).tolist()) if a.fail else set()
    idx, tcount = 0, 0
    for line in job:
        f = line.split()
        if f[0] != "acq":
            continue
        idx += 1
        plan, rounds, sess, seg, tok = f[2], int(f[3]), f[4], f[5], f[6]
        os.makedirs(os.path.join(a.out, sess), exist_ok=True)
        open(os.path.join(a.out, sess, f"env_{plan}_{seg}.txt"), "w").write("openssl OpenSSL 3.5.6 7 Apr 2026 (sim)\n")
        target = tok == "@TARGET"
        rc = 0
        if target:
            if tcount in failed:
                rc = 1
            tcount += 1
        segs.append([idx, "acq", plan, rounds, sess, seg, tok, 75, 71, "2026-01-01T00:00:00Z", "2026-01-01T00:14:00Z", rc, "0x0", 71.0])
        rows = []
        conds = [("A2S", "S"), ("A2P", "P")] if plan == "evalw_gcm35" else [("A2S", "S")] if plan == "a2s_gcm35" else [("K1S", "S")]
        nr = rounds if rc == 0 else rounds // 3
        G = balanced(rng, nr)
        off = rng.normal(0, a.offset_sd)
        blk = 0
        ee = {c: noise(rng, nr, a.sigma, a.ar) for c, _ in conds}
        for r in range(nr):
            for slot, (cond, ring) in enumerate(conds if r % 2 == 0 else conds[::-1]):
                if target:
                    x = 2.0 * (G[r] ^ vb[ring]) - 1.0
                    d = float(float(sb[ring] @ x) + off + ee[cond][r])
                    dhd, inp = "", "cpa"
                else:
                    dhd = int(rng.integers(190, 232))
                    d = float(a.s * dhd + ee[cond][r])
                    inp = "kk"
                if a.outliers and rng.random() < a.outliers:
                    d += 5.0 * float(rng.choice([-1, 1]))
                lvl = float(215.0 + 0.1 * r + rng.normal(0, 0.3))
                rows.append({"session": sess, "seg": seg, "round": r, "slot": slot, "block": blk, "cond": cond, "ring": ring,
                             "input": inp, "g": np.packbits(G[r]).tobytes().hex(), "d": repr(d), "n_a": 960, "n_b": 962,
                             "n_used": 1922, "n_raw": 2151, "level": repr(lvl), "mean_mA": f"{lvl:.5f}", "floor2": "0.06",
                             "sdw2": "28.8", "order": 1, "pat": 6, "half_us": 200000, "temp0": "60.0", "temp": "61.0",
                             "wall": "6.258", "paused": "0.0", "ops_s": "2840000.0", "nominal": "5.97", "t_mono0": f"{6.26 * blk:.3f}",
                             "t_unix": "0", "dhd": dhd, "few": 0})
                blk += 1
        with open(os.path.join(a.out, sess, f"{plan}_{seg}.csv.obs.csv"), "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS)
            w.writeheader()
            w.writerows(rows)
    with open(os.path.join(a.out, "segments.tsv"), "w") as fh:
        fh.write("idx\tkind\tplan\trounds\tsession\tseg\tkeytoken\tpause\tresume\tstart_utc\tend_utc\trc\tthrottled\ttemp_end\n")
        for s in segs:
            fh.write("\t".join(str(x) for x in s) + "\n")
    open(os.path.join(a.out, "STAGE1_DONE"), "w").close()
    open(os.path.join(a.out, "DONE"), "w").close()
    os.makedirs(os.path.join(a.out, "keys"), exist_ok=True)
    json.dump({"K_S": KS.hex(), "K_P": KP.hex(), "V_S": V["S"].hex(), "V_P": V["P"].hex(), "worker_seed": "sim"},
              open(os.path.join(a.out, "keys", "evalw_gcm35_a01.csv.key.json"), "w"))
    json.dump({"s": a.s, "sigma": a.sigma, "cv": a.cv, "ar": a.ar, "seed": a.seed}, open(os.path.join(a.out, "truth.json"), "w"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
