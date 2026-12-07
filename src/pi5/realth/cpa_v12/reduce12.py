#!/usr/bin/env python3
"""HOMARD V12 per-segment reduction: acq11 CSV + .raw  ->  <csv>.obs.csv  (one row per alternating run).

Numpy only (runs on the board between segments and on the analysis host).  It reproduces, for mode "alt" rows,
exactly the observation defined by the frozen V11 loader (v11core.load_v11): 25 ms skip, switch guard
max(8 ms, one ring revolution + 6 ms), d = mean(samples of member G / hi) - mean(samples of member ~G / lo).
No key material is read or written: cpa rows carry the public input G only; kk rows (known-key positive
control, separate published keys) carry the design's Hamming-distance difference `dhd` as the driver logged it.

    reduce12.py SEGMENT.csv [SEGMENT2.csv ...]
"""
from __future__ import annotations

import csv
import sys

import numpy as np

SKIP = 0.025          # s, start of every sampled window dropped
GUARD = 0.008         # s, minimum guard after a switch
COLS = ["session", "seg", "round", "slot", "block", "cond", "ring", "input", "g", "d", "n_a", "n_b", "n_used",
        "n_raw", "level", "mean_mA", "floor2", "sdw2", "order", "pat", "half_us", "temp0", "temp", "wall", "paused",
        "ops_s", "nominal", "t_mono0", "t_unix", "dhd", "few"]


def reduce_row(raw: np.ndarray, r: dict) -> dict:
    o, n = int(r["raw_off"]), int(r["raw_n"])
    x = raw[o:o + n]
    x = x[x[:, 0] >= 0]
    if len(x):
        x = x[x[:, 0] >= x[0, 0] + SKIP]
    kk = r["input"] == "kk"
    ops_s = int(r["ops"]) / float(r["win_s"])
    guard = max(GUARD, int(r["m"]) / max(ops_s, 1.0) + 0.006)
    half = int(r["half_us"]) * 1e-6
    pat = int(r["pat"])
    k0 = np.floor(x[:, 0] / half)
    k1 = np.floor(x[:, 1] / half)
    ok = (k0 == k1) & (x[:, 0] - k0 * half >= guard)
    lvl = (pat >> (k0.astype(int) & 3)) & 1
    lvl0_is_hi = r["lvl0"] == ("hi" if kk else "G")
    sign = np.where((lvl == 0) == lvl0_is_hi, 1.0, -1.0)
    a = x[ok & (sign > 0), 2]
    b = x[ok & (sign < 0), 2]
    g0 = bytes.fromhex(r["g_hex"])                       # g_hex of an alt run = the level-0 input
    g_hi = g0 if lvl0_is_hi else bytes(v ^ 0xFF for v in g0)
    out = {"session": r["session"], "seg": r["seg"], "round": int(r["round"]), "slot": int(r["slot"]),
           "block": int(r["block"]), "cond": r["cond"], "ring": r["ring"], "input": r["input"], "g": g_hi.hex(),
           "n_a": len(a), "n_b": len(b), "n_used": int(ok.sum()), "n_raw": n, "mean_mA": r["mean_mA"],
           "order": 1 if lvl0_is_hi else -1, "pat": pat, "half_us": int(r["half_us"]), "temp0": r["temp0_C"],
           "temp": r["temp_C"], "wall": r["wall_s"], "paused": r["paused_s"], "ops_s": repr(ops_s),
           "nominal": repr(float(x[-1, 1] - x[0, 0])) if len(x) else "0.0", "t_mono0": r["t_mono0"],
           "t_unix": r["t_unix"], "dhd": "", "few": 0, "d": "", "level": "", "floor2": "", "sdw2": ""}
    if len(a) < 4 or len(b) < 4:
        out["few"] = 1
        return out
    sdw2 = (a.var(ddof=1) * (len(a) - 1) + b.var(ddof=1) * (len(b) - 1)) / (len(a) + len(b) - 2)
    out["d"] = repr(float(a.mean() - b.mean()))
    out["level"] = repr(float(x[ok, 2].mean()))
    out["sdw2"] = repr(float(sdw2))
    out["floor2"] = repr(float(sdw2 * (1 / len(a) + 1 / len(b))))
    if kk:
        ring = r["ring"]
        h0, h1 = int(r["hd_S" if ring == "S" else "hd_P"]), int(r["hd_S1" if ring == "S" else "hd_P1"])
        out["dhd"] = (h0 - h1) if lvl0_is_hi else (h1 - h0)
    return out


def reduce_file(path: str) -> list[dict]:
    rows = list(csv.DictReader(open(path)))
    raw = np.fromfile(path + ".raw", dtype=np.float64)
    raw = raw[: (len(raw) // 3) * 3].reshape(-1, 3)
    out = []
    for r in rows:
        if r.get("mode") != "alt":
            raise SystemExit(f"{path}: reduce12 handles alternating runs only")
        if int(r["raw_off"]) + int(r["raw_n"]) > len(raw):
            break                                        # truncated tail of an interrupted segment
        out.append(reduce_row(raw, r))
    return out


def main() -> int:
    for path in sys.argv[1:]:
        obs = reduce_file(path)
        with open(path + ".obs.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=COLS)
            w.writeheader()
            w.writerows(obs)
        ds = np.array([float(o["d"]) for o in obs if o["d"] != ""])
        print(f"{path}: {len(obs)} runs, {int(sum(o['few'] for o in obs))} short, "
              f"sd_d {ds.std(ddof=1) if len(ds) > 2 else float('nan'):.4f} mA", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
