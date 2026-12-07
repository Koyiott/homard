#!/usr/bin/env python3
"""HOMARD V8 preregistered analysis (offline, Mac).  FROZEN: its sha256 is recorded in PREREG_V8.md
before the first evaluation block is acquired; any later change is a deviation and is reported.

Usage:  analyze8.py ROOT --sessions s1 s2 s3 [--out results.json]
ROOT/<session>/<cand>_<phase>.csv (+ .meta.json) and <cand>_<phase>.key.json (written by the worker,
read here only to score hypotheses).  Candidates: gcm30, gcm35, cmac35, ccm35.

Everything below is fixed in PREREG_V8.md §4-§6:
  pairs        kk: y = I(G_hi) - I(G_lo) per (round, condition);  cpa: d = I(G) - I(~G)
  exclusions   E1 a block with n < 100 rail samples drops its pair; E3 a pair whose difference is more
               than 8 robust SD (1.4826 MAD) from its (session, candidate, phase, condition) median is
               dropped.  Counts are reported.
  rate adj.    primary: difference minus b * (dlnrate - mean), b = OLS of the difference on dlnrate
               within (session, candidate, phase, condition); the hypothesis never enters the fit (it
               changes the variance, never the mean).  Unadjusted results are reported alongside.
  kk tests     per session: mean, moving-block bootstrap CI (L = 10 rounds), d_z; one-sided block
               sign-flip p (blocks of 10 consecutive rounds).  Pooled: inverse-variance mean of the
               session means; p from the session-stratified block sign-flip of the pooled statistic.
               Contrasts: S, S-P (primary, secret-specific), S-H, S-B; controls P, H, B (two-sided).
  cpa tests    rho(d, h(V_lab, G)) with h = 2 HD - n; per session circular-shift permutation p; pooled
               Fisher z (weights N - 3) with session-stratified circular-shift p; DiD rho_S - rho_P on
               V_lab; public positive control rho_P(V_pub); full-V rank among 10^4 random V'; per-byte
               ranks (all positions), guessing entropy, V-rank (histogram rank estimation).
  multiplicity Holm over candidates within each family (KK-S, KK-S-P, CPA); BH over all byte positions.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

SEED = 0x5EED8
B_BOOT = 10000
B_FLIP = 20000
B_PERM = 20000
L_BLOCK = 10
R_RANDOM_V = 10000
N_GE_SHUFFLE = 200
MIN_SAMPLES = 100
OUTLIER_K = 8.0
CANDS = ("gcm30", "gcm35", "cmac35", "ccm35")
CPA_CANDS = ("gcm30", "gcm35", "cmac35")
LAYOUT = {"gcm30": "3.0", "gcm35": "3.5", "cmac35": "3.5", "ccm35": "3.5"}
ALPHA = 0.05
NULL_Q = (2.5, 50, 95, 97.5, 98.333, 98.75, 99)   # 98.333 / 98.75 = one-sided Bonferroni 0.05/3, 0.05/4

SBOX = bytes.fromhex(
    "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0b7fd9326363ff7cc34a5e5f171d8311504c7"
    "23c31896059a071280e2eb27b27509832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cfd0efaafb"
    "434d338545f9027f503c9fa851a3408f929d38f5bcb6da2110fff3d2cd0c13ec5f974417c4a77e3d645d197360814fdc222a"
    "908846eeb814de5e0bdbe0323a0a4906245cc2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08ba78252e1ca6b4c6"
    "e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9ee1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d"
    "0fb054bb16")


# ----------------------------------------------------------------------------- secret partner maps
def expand128(key: bytes) -> bytes:
    w = bytearray(key) + bytearray(160)
    rc = 1
    for i in range(4, 44):
        t = bytearray(w[4 * (i - 1):4 * i])
        if i % 4 == 0:
            t = bytearray([SBOX[t[1]] ^ rc, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]])
            rc = ((rc << 1) ^ (0x1B if rc & 0x80 else 0)) & 0xFF
        for j in range(4):
            w[4 * i + j] = w[4 * (i - 4) + j] ^ t[j]
    return bytes(w)


def dbl(b: bytes) -> bytes:
    v = int.from_bytes(b, "big") << 1
    if v >> 128:
        v = (v & ((1 << 128) - 1)) ^ 0x87
    return v.to_bytes(16, "big")


def partner(cand: str, key: bytes) -> bytes:
    """Independent re-implementation of the worker's V (asserted equal to the worker's key file)."""
    if cand == "gcm30":
        w = expand128(key)
        return w[0:15] + w[16:31]
    if cand == "gcm35":
        w = expand128(key)
        return w[8:23] + w[24:39]
    if cand == "cmac35":
        e = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        L = e.update(bytes(16)) + e.finalize()
        return dbl(dbl(L))[:15]
    if cand == "ccm35":
        return expand128(key)[0:8]
    raise ValueError(cand)


def bits(b: bytes) -> np.ndarray:
    return np.unpackbits(np.frombuffer(b, dtype=np.uint8)).astype(np.int8)


# ----------------------------------------------------------------------------- loading
def load_phase(sdir: Path, cand: str, phase: str):
    csvp = sdir / f"{cand}_{phase}.csv"
    if not csvp.exists():
        return None
    meta = json.loads(Path(str(csvp) + ".meta.json").read_text())
    key = json.loads((sdir / f"{cand}_{phase}.key.json").read_text())
    K = bytes.fromhex(key["K_lab"])
    V = partner(cand, K)
    assert V.hex() == key["V_lab"], f"{csvp}: independent V != worker V"
    Kp = bytes.fromhex(meta["info"]["K_pub"])
    Vp = partner(cand, Kp)
    assert Vp.hex() == meta["info"]["V_pub"], f"{csvp}: independent V_pub != worker V_pub"
    rows = list(csv.DictReader(csvp.open()))
    blocks: dict[tuple[int, str], dict[str, dict]] = defaultdict(dict)
    for r in rows:
        blocks[(int(r["round"]), r["cond"])][r["member"]] = r
    hi, lo = ("hi", "lo") if phase == "kk" else ("G", "N")
    pairs = []
    excl = {"E1_samples": 0, "incomplete": 0, "E3_outlier": 0}
    for (rnd, cond), m in sorted(blocks.items()):
        if hi not in m or lo not in m:
            excl["incomplete"] += 1
            continue
        a, b = m[hi], m[lo]
        if int(a["n"]) < MIN_SAMPLES or int(b["n"]) < MIN_SAMPLES:
            excl["E1_samples"] += 1
            continue
        ra = int(a["ops"]) / (int(a["elapsed_ns"]) * 1e-9)
        rb = int(b["ops"]) / (int(b["elapsed_ns"]) * 1e-9)
        p = {"round": rnd, "cond": cond, "y": float(a["mean_mA"]) - float(b["mean_mA"]),
             "dlnr": math.log(ra) - math.log(rb), "rate": 0.5 * (ra + rb),
             "level": 0.5 * (float(a["mean_mA"]) + float(b["mean_mA"])),
             "temp": 0.5 * (float(a["temp_C"]) + float(b["temp_C"])),
             "t": 0.5 * (float(a["t_unix"]) + float(b["t_unix"])),
             "block_sd": 0.5 * (float(a["std_mA"]) / math.sqrt(int(a["n"])) + float(b["std_mA"]) / math.sqrt(int(b["n"]))),
             "g": bytes.fromhex(a["g_hex"]), "paused": float(a["paused_s"]) + float(b["paused_s"])}
        if phase == "kk":
            p["dhd_lab"] = int(a["hd_lab"]) - int(b["hd_lab"])
            p["dhd_pub"] = int(a["hd_pub"]) - int(b["hd_pub"])
        pairs.append(p)
    by = defaultdict(list)
    for p in pairs:
        by[p["cond"]].append(p)
    out = {}
    for cond, ps in by.items():
        y = np.array([p["y"] for p in ps])
        med = np.median(y)
        mad = 1.4826 * np.median(np.abs(y - med))
        keep = np.abs(y - med) <= OUTLIER_K * mad if mad > 0 else np.ones(len(y), bool)
        excl["E3_outlier"] += int((~keep).sum())
        ps = [p for p, k in zip(ps, keep) if k]
        dl = np.array([p["dlnr"] for p in ps])
        yy = np.array([p["y"] for p in ps])
        b = float(np.cov(yy, dl)[0, 1] / np.var(dl, ddof=1)) if len(ps) > 2 and np.var(dl) > 0 else 0.0
        for p in ps:
            p["y_raw"] = p["y"]
            p["y_adj"] = p["y"] - b * (p["dlnr"] - dl.mean())
        out[cond] = {"pairs": ps, "rate_b": b}
    return {"meta": meta, "V": V, "Vpub": Vp, "K": K, "conds": out, "excl": excl, "n_rows": len(rows)}


# ----------------------------------------------------------------------------- statistics helpers
def block_ids(n: int) -> np.ndarray:
    return np.arange(n) // L_BLOCK


def mbb_ci(y: np.ndarray, rng: np.random.Generator, stat=np.mean) -> tuple[float, float, float]:
    """Moving-block bootstrap (block L_BLOCK) percentile CI and SE of stat(y)."""
    n = len(y)
    if n < 2:
        return float("nan"), float("nan"), float("nan")
    L = min(L_BLOCK, n)
    nb = math.ceil(n / L)
    starts = rng.integers(0, n - L + 1, size=(B_BOOT, nb))
    idx = (starts[:, :, None] + np.arange(L)[None, None, :]).reshape(B_BOOT, -1)[:, :n]
    bs = np.array([stat(y[i]) for i in idx]) if stat is not np.mean else y[idx].mean(axis=1)
    return float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5)), float(bs.std(ddof=1))


def flip_signs(n: int, rng: np.random.Generator, B: int) -> np.ndarray:
    nb = math.ceil(n / L_BLOCK)
    s = rng.choice((-1.0, 1.0), size=(B, nb))
    return s[:, block_ids(n)]


def holm(ps: dict[str, float]) -> dict[str, float]:
    items = sorted((p, k) for k, p in ps.items() if p is not None and not math.isnan(p))
    m = len(items)
    adj, run = {}, 0.0
    for i, (p, k) in enumerate(items):
        run = max(run, min(1.0, (m - i) * p))
        adj[k] = run
    return adj


def bh(ps: list[float]) -> list[float]:
    m = len(ps)
    order = np.argsort(ps)
    adj = np.empty(m)
    run = 1.0
    for rank in range(m, 0, -1):
        i = order[rank - 1]
        run = min(run, ps[i] * m / rank)
        adj[i] = run
    return adj.tolist()


def corr(x: np.ndarray, y: np.ndarray) -> float:
    x = x - x.mean()
    y = y - y.mean()
    den = math.sqrt(float((x * x).sum() * (y * y).sum()))
    return float((x * y).sum() / den) if den > 0 else 0.0


def colcorr(d: np.ndarray, H: np.ndarray) -> np.ndarray:
    dc = d - d.mean()
    Hc = H - H.mean(axis=0)
    den = np.sqrt((dc ** 2).sum() * (Hc ** 2).sum(axis=0))
    den[den == 0] = np.inf
    return (dc @ Hc) / den


def acf(x: np.ndarray, lags: int = 10) -> list[float]:
    x = x - x.mean()
    v = float((x * x).sum())
    return [float((x[:-k] * x[k:]).sum() / v) if v > 0 and len(x) > k else float("nan") for k in range(1, lags + 1)]


def noise_char(ps: list[dict], key: str) -> dict:
    y = np.array([p[key] for p in ps])
    lv = np.array([p["level"] for p in ps])
    t = np.array([p["t"] for p in ps])
    a = acf(y)
    r1 = a[0] if not math.isnan(a[0]) else 0.0
    n = len(y)
    neff = n * (1 - r1) / (1 + r1) if r1 > -1 else n
    th = (t - t.min()) / 3600.0
    drift = float(np.polyfit(th, lv, 1)[0]) if n > 2 and th.max() > 0 else float("nan")
    temp = np.array([p["temp"] for p in ps])
    return {"n_pairs": n, "sd_pair_mA": float(y.std(ddof=1)) if n > 1 else float("nan"),
            "mean_block_se_mA": float(np.mean([p["block_sd"] for p in ps])),
            "acf_pair_diff_1_10": a, "acf_level_1_10": acf(lv), "n_eff_lag1": float(neff),
            "level_mean_mA": float(lv.mean()), "level_drift_mA_per_h": drift,
            "level_sd_mA": float(lv.std(ddof=1)) if n > 1 else float("nan"),
            "temp_median_C": float(np.median(temp)), "temp_max_C": float(temp.max()),
            "corr_level_temp": corr(lv, temp) if n > 2 else float("nan"),
            "paused_s_total": float(sum(p["paused"] for p in ps)),
            "span_h": float(th.max()) if n else 0.0}


# ----------------------------------------------------------------------------- KK
KK_CONTRASTS = ("S", "P", "H", "B", "S-P", "S-H", "S-B")


def kk_series(ph: dict, contrast: str, key: str) -> tuple[np.ndarray, np.ndarray]:
    """Per-round values of a condition or paired difference, ordered by round."""
    c = ph["conds"]
    if "-" not in contrast:
        ps = c.get(contrast, {"pairs": []})["pairs"]
        return np.array([p["round"] for p in ps]), np.array([p[key] for p in ps])
    a, b = contrast.split("-")
    A = {p["round"]: p[key] for p in c.get(a, {"pairs": []})["pairs"]}
    Bm = {p["round"]: p[key] for p in c.get(b, {"pairs": []})["pairs"]}
    rr = sorted(set(A) & set(Bm))
    return np.array(rr), np.array([A[r] - Bm[r] for r in rr])


def kk_session(ph: dict, rng: np.random.Generator, key: str) -> dict:
    res = {}
    for con in KK_CONTRASTS:
        _, y = kk_series(ph, con, key)
        if len(y) < 4:
            res[con] = None
            continue
        lo, hi, se = mbb_ci(y, rng)
        sdv = float(y.std(ddof=1))
        dz = float(y.mean() / sdv) if sdv > 0 else float("nan")
        dlo, dhi, _ = mbb_ci(y, rng, stat=lambda v: v.mean() / v.std(ddof=1))
        F = flip_signs(len(y), rng, B_FLIP)
        null = (F * y[None, :]).mean(axis=1)
        m = float(y.mean())
        p1 = float((np.sum(null >= m) + 1) / (B_FLIP + 1))
        p2 = float((np.sum(np.abs(null) >= abs(m)) + 1) / (B_FLIP + 1))
        res[con] = {"n": int(len(y)), "mean_mA": m, "ci95": [lo, hi], "se_boot": se, "sd": sdv,
                    "se_nominal": sdv / math.sqrt(len(y)), "se_inflation_boot_over_nominal": se / (sdv / math.sqrt(len(y))),
                    "d_z": dz, "d_z_ci95": [dlo, dhi], "p_one_sided": p1, "p_two_sided": p2,
                    "null_q": {str(q): float(np.percentile(null, q)) for q in NULL_Q},
                    "null_hist": np.histogram(null, bins=40)[0].tolist(),
                    "null_edges": np.histogram(null, bins=40)[1].tolist()}
    # per-bit slope (S) and public positive control (P on the public hypothesis)
    S = ph["conds"].get("S", {"pairs": []})["pairs"]
    if S:
        dh = np.mean([p["dhd_lab"] for p in S])
        res["S_slope_uA_per_bit"] = float(np.mean([p[key] for p in S]) / dh * 1e3) if dh else None
        res["S_mean_dHD_bits"] = float(dh)
        res["S_rate_ops_per_s"] = float(np.mean([p["rate"] for p in S]))
        if res["S_slope_uA_per_bit"] is not None:
            res["S_kappa_f_pC_per_bit"] = res["S_slope_uA_per_bit"] * 1e-6 / res["S_rate_ops_per_s"] * 1e12
    P = ph["conds"].get("P", {"pairs": []})["pairs"]
    if len(P) > 3:
        y = np.array([p[key] for p in P]); x = np.array([p["dhd_pub"] for p in P], float)
        res["P_public_slope_uA_per_bit"] = float(np.cov(y, x)[0, 1] / np.var(x, ddof=1) * 1e3) if np.var(x) > 0 else None
        res["P_public_corr"] = corr(y, x)
    return res


def kk_pooled(phs: list[dict], rng: np.random.Generator, key: str, sess: list[dict]) -> dict:
    out = {}
    for con in KK_CONTRASTS:
        ys = [kk_series(ph, con, key)[1] for ph in phs]
        ok = [i for i, y in enumerate(ys) if len(y) >= 4 and sess[i].get(con)]
        if not ok:
            out[con] = None
            continue
        # round-weighted pooled mean (weights n_i fixed by design, not by noisy SE estimates);
        # CI: session-stratified moving-block bootstrap; p: session-stratified block sign-flip
        means = np.array([ys[i].mean() for i in ok])
        w = np.array([len(ys[i]) for i in ok], float)
        pm = float((w * means).sum() / w.sum())
        ses = np.array([sess[i][con]["se_boot"] for i in ok])
        Q = float(((means - pm) ** 2 / ses ** 2).sum())
        I2 = float(max(0.0, (Q - (len(ok) - 1)) / Q)) if Q > 0 else 0.0
        boot = np.zeros(B_BOOT)
        nulls = np.zeros(B_FLIP)
        for wi, i in zip(w, ok):
            y = ys[i]
            n = len(y)
            L = min(L_BLOCK, n)
            nb = math.ceil(n / L)
            st = rng.integers(0, n - L + 1, size=(B_BOOT, nb))
            idx = (st[:, :, None] + np.arange(L)[None, None, :]).reshape(B_BOOT, -1)[:, :n]
            boot += wi * y[idx].mean(axis=1)
            nulls += wi * (flip_signs(n, rng, B_FLIP) * y[None, :]).mean(axis=1)
        boot /= w.sum()
        nulls /= w.sum()
        pse = float(boot.std(ddof=1))
        p1 = float((np.sum(nulls >= pm) + 1) / (B_FLIP + 1))
        p2 = float((np.sum(np.abs(nulls) >= abs(pm)) + 1) / (B_FLIP + 1))
        allv = np.concatenate([ys[i] for i in ok])
        out[con] = {"sessions": len(ok), "mean_mA": pm,
                    "ci95": [float(np.percentile(boot, 2.5)), float(np.percentile(boot, 97.5))],
                    "se": pse, "d_z_pooled": float(allv.mean() / allv.std(ddof=1)),
                    "cochran_Q": Q, "I2": I2, "p_one_sided": p1, "p_two_sided": p2,
                    "null_q": {str(q): float(np.percentile(nulls, q)) for q in NULL_Q},
                    "null_hist": np.histogram(nulls, bins=40)[0].tolist(),
                    "null_edges": np.histogram(nulls, bins=40)[1].tolist()}
    return out


# ----------------------------------------------------------------------------- CPA
def hvec(G: np.ndarray, V: bytes) -> np.ndarray:
    return (2 * (G ^ bits(V)).sum(axis=1) - G.shape[1]).astype(float)


def circ_null(d: np.ndarray, h: np.ndarray, rng: np.random.Generator, B: int) -> np.ndarray:
    n = len(d)
    sh = rng.integers(min(50, n // 4), n - min(50, n // 4), size=B)
    dc = (d - d.mean()) / np.linalg.norm(d - d.mean())
    hc = (h - h.mean()) / np.linalg.norm(h - h.mean())
    # correlation of d with h rolled by s: use FFT circular cross-correlation once
    cc = np.real(np.fft.ifft(np.fft.fft(dc) * np.conj(np.fft.fft(hc))))
    return cc[sh]


def vrank_hist(scores: np.ndarray, true_bytes: bytes, nbins: int = 1024) -> dict:
    """Histogram rank estimation (Glowacz et al. 2015) of the secret vector V under additive per-byte
    scores (vlen x 256, higher = better).  Exact integer-count convolution (no FFT)."""
    lo, hi = float(scores.min()), float(scores.max())
    width = (hi - lo) / (nbins - 1) if hi > lo else 1.0
    idx = np.clip(np.floor((scores - lo) / width).astype(int), 0, nbins - 1)
    hist = np.array([1.0])
    T = 0
    for b in range(scores.shape[0]):
        hist = np.convolve(hist, np.bincount(idx[b], minlength=nbins).astype(float))
        T += int(idx[b, true_bytes[b]])
    nb = scores.shape[0]
    lower = hist[T + nb:].sum() + 1.0           # surely better, plus the true vector itself
    upper = hist[max(0, T - nb + 1):].sum()     # possibly better (includes the true vector)
    return {"log2_rank_lower": math.log2(max(lower, 1.0)), "log2_rank_upper": math.log2(max(upper, 1.0)),
            "log2_space": 8.0 * nb}


def cpa_session(ph: dict, rng: np.random.Generator, key: str, cand: str) -> dict:
    res: dict = {}
    V, Vp = ph["V"], ph["Vpub"]
    for cond in ("S", "P"):
        ps = ph["conds"].get(cond, {"pairs": []})["pairs"]
        if len(ps) < 20:
            res[cond] = None
            continue
        d = np.array([p[key] for p in ps])
        G = np.stack([bits(p["g"]) for p in ps])
        hl, hp = hvec(G, V), hvec(G, Vp)
        r = {"n": len(d), "rho_Vlab": corr(d, hl), "rho_Vpub": corr(d, hp)}
        nl = circ_null(d, hl, rng, B_PERM)
        r["p_Vlab_one_sided"] = float((np.sum(nl >= r["rho_Vlab"]) + 1) / (B_PERM + 1))
        r["p_Vlab_two_sided"] = float((np.sum(np.abs(nl) >= abs(r["rho_Vlab"])) + 1) / (B_PERM + 1))
        npub = circ_null(d, hp, rng, B_PERM)
        r["p_Vpub_one_sided"] = float((np.sum(npub >= r["rho_Vpub"]) + 1) / (B_PERM + 1))
        z = math.atanh(r["rho_Vlab"]); se = 1 / math.sqrt(len(d) - 3)
        r["rho_Vlab_ci95"] = [math.tanh(z - 1.96 * se), math.tanh(z + 1.96 * se)]
        r["null_q"] = {str(q): float(np.percentile(nl, q)) for q in NULL_Q}
        r["null_hist"] = np.histogram(nl, bins=40)[0].tolist()
        r["null_edges"] = np.histogram(nl, bins=40)[1].tolist()
        r["slope_uA_per_bit"] = float(np.cov(d, hl)[0, 1] / np.var(hl, ddof=1) * 1e3)  # d = s*h, s per bit of HD
        r["rate_ops_per_s"] = float(np.mean([p["rate"] for p in ps]))
        r["kappa_f_pC_per_bit"] = r["slope_uA_per_bit"] * 1e-6 / r["rate_ops_per_s"] * 1e12
        if cond == "S":
            nb = G.shape[1]
            Vr = rng.integers(0, 2, size=(R_RANDOM_V, nb)).astype(float)
            Gf = G.astype(float)
            Hr = 2 * (Gf.sum(1)[:, None] + Vr.sum(1)[None, :] - 2 * Gf @ Vr.T) - nb
            rand_r = colcorr(d, Hr)
            r["fullV_rank"] = int(np.sum(rand_r >= r["rho_Vlab"])) + 1
            r["fullV_rank_of"] = R_RANDOM_V + 1
            cb = np.unpackbits(np.arange(256, dtype=np.uint8)[:, None], axis=1).astype(float)
            vlen = nb // 8
            Hbs = []
            for b in range(vlen):
                Gb = G[:, 8 * b:8 * b + 8].astype(float)
                Hbs.append(2 * (Gb.sum(1)[:, None] + cb.sum(1)[None, :] - 2 * Gb @ cb.T) - 8)

            def byte_scores(dv: np.ndarray) -> np.ndarray:
                return np.stack([colcorr(dv, Hb) for Hb in Hbs])
            sc = byte_scores(d)
            ranks = [int(np.sum(sc[b] > sc[b, V[b]])) + 1 for b in range(vlen)]
            r["byte_ranks"] = ranks
            r["byte_rho_true"] = [float(sc[b, V[b]]) for b in range(vlen)]
            r["byte_p_rank"] = [rk / 256 for rk in ranks]
            r["guessing_entropy_mean_rank"] = float(np.mean(ranks))
            r["bytes_rank1"] = int(sum(1 for x in ranks if x == 1))
            null_ge = []
            for _ in range(N_GE_SHUFFLE):
                dp = rng.permutation(d)
                s2 = byte_scores(dp)
                null_ge.append(np.mean([np.sum(s2[b] > s2[b, V[b]]) + 1 for b in range(vlen)]))
            null_ge = np.array(null_ge)
            r["ge_null_mean_sd"] = [float(null_ge.mean()), float(null_ge.std())]
            r["p_ge"] = float((np.sum(null_ge <= r["guessing_entropy_mean_rank"]) + 1) / (N_GE_SHUFFLE + 1))
            r["vrank"] = vrank_hist(sc, V)
            r["full_V_recovered"] = bool(all(x == 1 for x in ranks))
            r["acf_d_1_10"] = acf(d)
        res[cond] = r
    if res.get("S") and res.get("P"):
        res["did_rho_S_minus_P_Vlab"] = res["S"]["rho_Vlab"] - res["P"]["rho_Vlab"]
    return res


def cpa_pooled(phs: list[dict], rng: np.random.Generator, key: str) -> dict:
    out = {}
    for cond in ("S", "P"):
        ds, hs, hps = [], [], []
        for ph in phs:
            ps = ph["conds"].get(cond, {"pairs": []})["pairs"]
            if len(ps) < 20:
                continue
            d = np.array([p[key] for p in ps])
            G = np.stack([bits(p["g"]) for p in ps])
            ds.append(d); hs.append(hvec(G, ph["V"])); hps.append(hvec(G, ph["Vpub"]))
        if not ds:
            out[cond] = None
            continue
        w = np.array([len(d) - 3 for d in ds], float)
        for name, H in (("Vlab", hs), ("Vpub", hps)):
            zs = np.array([math.atanh(corr(d, h)) for d, h in zip(ds, H)])
            zp = float((w * zs).sum() / w.sum())
            null = np.zeros(B_PERM)
            for wi, d, h in zip(w, ds, H):
                null += wi * np.arctanh(np.clip(circ_null(d, h, rng, B_PERM), -0.999999, 0.999999))
            null /= w.sum()
            se = 1 / math.sqrt(w.sum())
            out.setdefault(cond, {})[name] = {
                "rho_pooled": math.tanh(zp), "ci95": [math.tanh(zp - 1.96 * se), math.tanh(zp + 1.96 * se)],
                "p_one_sided": float((np.sum(null >= zp) + 1) / (B_PERM + 1)),
                "p_two_sided": float((np.sum(np.abs(null) >= abs(zp)) + 1) / (B_PERM + 1)),
                "per_session_rho": [math.tanh(z) for z in zs], "n": [int(len(d)) for d in ds],
                "null_q": {str(q): math.tanh(float(np.percentile(null, q))) for q in NULL_Q},
                "null_hist": np.histogram(np.tanh(null), bins=40)[0].tolist(),
                "null_edges": np.histogram(np.tanh(null), bins=40)[1].tolist(),
                "z_pooled": zp}
    if out.get("S") and out.get("P"):
        # DiD on V_lab: pooled z_S - z_P; null by independent circular shifts of both
        zS, zP = out["S"]["Vlab"]["z_pooled"], out["P"]["Vlab"]["z_pooled"]
        diff = zS - zP
        se = math.sqrt(1 / sum(n - 3 for n in out["S"]["Vlab"]["n"]) + 1 / sum(n - 3 for n in out["P"]["Vlab"]["n"]))
        out["did_z_S_minus_P_Vlab"] = {"value": diff, "se": se, "ci95": [diff - 1.96 * se, diff + 1.96 * se],
                                       "p_one_sided_normal": float(0.5 * math.erfc(diff / se / math.sqrt(2)))}
    return out


# ----------------------------------------------------------------------------- decisions
def decide(res: dict) -> dict:
    """Pre-registered claim rules (PREREG_V8.md §6)."""
    dec: dict = {"holm": {}}
    fam = {"KK_S": {}, "KK_SmP": {}, "CPA_S": {}}
    for c in CANDS:
        k = res["kk"].get(c, {}).get("pooled", {})
        if k.get("S"):
            fam["KK_S"][c] = k["S"]["p_one_sided"]
        if k.get("S-P"):
            fam["KK_SmP"][c] = k["S-P"]["p_one_sided"]
        cp = res["cpa"].get(c, {}).get("pooled", {})
        if cp.get("S"):
            fam["CPA_S"][c] = cp["S"]["Vlab"]["p_one_sided"]
    for f, ps in fam.items():
        dec["holm"][f] = holm(ps)
    for c in CANDS:
        d: dict = {}
        k = res["kk"].get(c)
        if k:
            sess = [k["sessions"][s] for s in k["sessions"]]
            pooled = k["pooled"]
            smp = [s.get("S-P") for s in sess]
            # control rule (PREREG §6): per control, Holm over the 3 controls of this candidate on the
            # two-sided pooled p >= 0.05, OR the pooled CI lies inside +-50 % of the pooled S effect
            cp2 = holm({x: pooled[x]["p_two_sided"] for x in ("P", "H", "B") if pooled.get(x)})
            Sm = abs(pooled["S"]["mean_mA"]) if pooled.get("S") else 0.0
            ctrl = {x: bool(pooled.get(x) and (cp2.get(x, 0) >= ALPHA or
                                               (-0.5 * Sm < pooled[x]["ci95"][0] and pooled[x]["ci95"][1] < 0.5 * Sm)))
                    for x in ("P", "H", "B")}
            ctrl_ok = all(ctrl.values())
            rep = (len(smp) == 3 and all(s and s["mean_mA"] > 0 for s in smp)
                   and sum(1 for s in smp if s and s["p_one_sided"] < 0.05) >= 2)
            d["minimum"] = {
                "KK_S_holm_p": dec["holm"]["KK_S"].get(c), "KK_SmP_holm_p": dec["holm"]["KK_SmP"].get(c),
                "controls_P_H_B_null": ctrl_ok, "controls_detail": ctrl, "controls_holm_p2": cp2, "sessions_reproduce_SmP": rep,
                "S_minus_H_p": pooled.get("S-H", {}) and pooled["S-H"]["p_one_sided"],
                "S_minus_B_p": pooled.get("S-B", {}) and pooled["S-B"]["p_one_sided"]}
            d["minimum"]["MET"] = bool(
                (dec["holm"]["KK_S"].get(c, 1) < ALPHA) and (dec["holm"]["KK_SmP"].get(c, 1) < ALPHA)
                and ctrl_ok and rep and (d["minimum"]["S_minus_H_p"] or 1) < ALPHA
                and (d["minimum"]["S_minus_B_p"] or 1) < ALPHA)
        cp = res["cpa"].get(c)
        if cp and cp["pooled"].get("S"):
            S = cp["pooled"]["S"]["Vlab"]
            P = cp["pooled"].get("P", {}).get("Vlab") if cp["pooled"].get("P") else None
            did = cp["pooled"].get("did_z_S_minus_P_Vlab")
            d["stronger"] = {
                "CPA_holm_p": dec["holm"]["CPA_S"].get(c),
                "all_sessions_positive": all(x > 0 for x in S["per_session_rho"]) and len(S["per_session_rho"]) == 3,
                "P_Vlab_ci_contains_0": bool(P and P["ci95"][0] <= 0 <= P["ci95"][1]),
                "P_Vlab_within_half_rhoS": bool(P and -0.5 * abs(S["rho_pooled"]) < P["ci95"][0] and P["ci95"][1] < 0.5 * abs(S["rho_pooled"])),
                "DiD_p_one_sided": did and did["p_one_sided_normal"]}
            d["stronger"]["MET"] = bool(
                (d["stronger"]["CPA_holm_p"] or 1) < ALPHA and d["stronger"]["all_sessions_positive"]
                and (d["stronger"]["P_Vlab_ci_contains_0"] or d["stronger"]["P_Vlab_within_half_rhoS"])
                and (d["stronger"]["DiD_p_one_sided"] or 1) < ALPHA)
            sess = cp["sessions"]
            rec = [s for s in sess if sess[s].get("S") and sess[s]["S"]["vrank"]["log2_rank_upper"] <= 32]
            d["strongest"] = {"sessions_with_log2_Vrank_upper_le_32": rec,
                              "sessions_full_V_recovered": [s for s in sess if sess[s].get("S") and sess[s]["S"]["full_V_recovered"]],
                              "MET": len(rec) >= 2}
        dec[c] = d
    return dec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("--sessions", nargs="+", required=True)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()
    rng = np.random.default_rng(SEED)
    res: dict = {"analysis_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                 "sessions": args.sessions, "kk": {}, "cpa": {}, "noise": {}, "exclusions": {}}
    for c in CANDS:
        for phase in ("kk", "cpa"):
            phs, names = [], []
            for s in args.sessions:
                ph = load_phase(args.root / s, c, phase)
                if ph is None:
                    continue
                phs.append(ph); names.append(s)
                res["exclusions"][f"{s}/{c}_{phase}"] = ph["excl"] | {"rows": ph["n_rows"]}
                for cond, v in ph["conds"].items():
                    res["noise"][f"{s}/{c}_{phase}/{cond}"] = noise_char(v["pairs"], "y_adj") | {"rate_b": v["rate_b"]}
            if not phs:
                continue
            for key, tag in (("y_adj", "adjusted"), ("y_raw", "raw")):
                if phase == "kk":
                    sess = [kk_session(ph, rng, key) for ph in phs]
                    pooled = kk_pooled(phs, rng, key, sess)
                    block = {"sessions": dict(zip(names, sess)), "pooled": pooled}
                else:
                    if c not in CPA_CANDS:
                        continue
                    sess = [cpa_session(ph, rng, key, c) for ph in phs]
                    block = {"sessions": dict(zip(names, sess)), "pooled": cpa_pooled(phs, rng, key)}
                if tag == "adjusted":
                    res[phase][c] = block
                else:
                    res[phase].setdefault(c, {})["raw"] = {"pooled": block["pooled"],
                                                           "sessions_brief": {n: {k: (v.get("mean_mA") if isinstance(v, dict) and "mean_mA" in v else (v.get("rho_Vlab") if isinstance(v, dict) and "rho_Vlab" in v else None))
                                                                                  for k, v in s.items()} for n, s in block["sessions"].items()}}
    res["decisions"] = decide(res)
    bh_rows = []
    for c, cp in res["cpa"].items():
        for s, r in cp.get("sessions", {}).items():
            if r.get("S"):
                for b, p in enumerate(r["S"]["byte_p_rank"]):
                    bh_rows.append((c, s, b, p))
    if bh_rows:
        adj = bh([r[3] for r in bh_rows])
        res["byte_positions_bh"] = [{"cand": c, "session": s, "byte": b, "p_rank": p, "q_bh": q}
                                    for (c, s, b, p), q in zip(bh_rows, adj)]
    out = args.out or (args.root / "results_v8.json")
    out.write_text(json.dumps(res, indent=1, default=float))
    print(out)
    for c in CANDS:
        print(c, json.dumps(res["decisions"].get(c, {}), default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
