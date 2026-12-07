#!/usr/bin/env python3
"""HOMARD V12 — CPA ranking statistics on the fixed-key A2 campaign (CPA_V12_PLAN.md §6).

Two steps, so that everything the measurements say is fixed before any key material is read:

    rank12.py estimate RUN --out EST.json
        Blind.  Reads only the reduced tables (*.obs.csv), segments.tsv, job.txt and the env snapshots.
        Writes, per ring and scope, the per-bit statistics c_b, the implied bit vector, the per-byte CPA
        maximiser, noise and quality figures, the known-key slope of the campaign's kk segments and the
        accuracy that slope and noise predict.  The sha256 of EST.json is the commitment.

    rank12.py score RUN --est EST.json --keys KEYDIR --out RESULTS.json [--K 10000]
        Opens the sealed key file(s), checks V with the independent V8 partner map, recomputes the estimate and
        refuses to continue if it differs from EST.json, then computes the preregistered ranking statistics,
        nulls, controls and the prediction check.  Prints statistics only (never key bytes or estimates).

Model (fixed, no fitted parameter): d = I(G) - I(~G) = s * h(V, G), h = 2 HD(V, G) - 240, s > 0.
Bit statistic  c_b = sum_i dc_i * gc_ib   (dc, gc = d and the +-1 coded bit b of G, centred within segment).
               s > 0  =>  c_b > 0 predicts V_b = 0, c_b < 0 predicts V_b = 1.
Byte statistic rho_j(k) = Pearson correlation (segment-centred, pooled) between d and the byte-wise predictor
               h_j(k, G) = sum over the 8 bits of byte j of gc_ib * (1 - 2 k_b); rank of the true byte =
               1 + number of k with rho_j(k) > rho_j(true).
"""
from __future__ import annotations

import argparse
import calendar
import csv
import glob
import hashlib
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
NB, NBYTE = 240, 30
LEVTOL, OUTK, E1FRAC, MINUNIT = 8.0, 8.0, 0.6, 20
CONTACT_PAD = 10.0     # s, Amendment 1 (E5): margin around every logged contact with the board
GRID = [250, 500, 1000, 1500, 2000, 3000, 4000, 5000, 7500, 10000, 12500, 15000, 17500, 20000, 22500, 25000]
SCOPES = (("S", "stage1"), ("P", "stage1"), ("S", "stage2"), ("S", "all"))
EMAT = np.array([[1.0 - 2.0 * ((k >> (7 - b)) & 1) for b in range(8)] for k in range(256)])   # 256 x 8, MSB first
REGIONS = {"rk0[8..15]": range(0, 8), "rk1[0..6]": range(8, 15), "rk1[8..15]": range(15, 23), "rk2[0..6]": range(23, 30)}


# ----------------------------------------------------------------------------- job / segments
def read_job(run: str) -> list[dict]:
    out, stage = [], 1
    for line in open(os.path.join(run, "job.txt")):
        f = line.split()
        if not f or f[0].startswith("#"):
            continue
        if f[0] == "mark" and len(f) > 1 and f[1] == "STAGE1_DONE":
            stage = 2
            continue
        if f[0] != "acq":
            continue
        out.append({"order": len(out), "plan": f[2], "rounds": int(f[3]), "session": f[4], "seg": f[5],
                    "target": f[6] == "@TARGET", "stage": stage})
    return out


def read_segments(run: str) -> dict:
    p = os.path.join(run, "segments.tsv")
    if not os.path.exists(p):
        return {}
    return {(r["session"], r["seg"], r["plan"]): r for r in csv.DictReader(open(p), delimiter="\t")}


def openssl_line(run: str, s: dict) -> str:
    p = os.path.join(run, s["session"], f"env_{s['plan']}_{s['seg']}.txt")
    if not os.path.exists(p):
        return "?"
    for line in open(p):
        if line.startswith("openssl "):
            return line.strip()
    return "?"


def read_contacts() -> list[list[str]]:
    """Amendment 1: contacts12.txt, one line per contact with the board: start_utc end_utc label..."""
    p = os.path.join(HERE, "contacts12.txt")
    if not os.path.exists(p):
        return []
    return [f for f in (line.split() for line in open(p)) if len(f) >= 2 and not f[0].startswith("#")]


def _epoch(utc: str) -> float:
    return float(calendar.timegm(time.strptime(utc, "%Y-%m-%dT%H:%M:%SZ")))


def load_segment(run: str, s: dict, contacts: list | None = None) -> list[dict]:
    """Rows of one segment with the exclusion code attached (E5 contact, E4 level, E1 samples, E3 outlier).
    E5 (Amendment 1): the run [t_unix - wall, t_unix] overlaps a logged contact with the board, padded by
    CONTACT_PAD on both sides.  It depends on contact times only, never on measured values."""
    path = os.path.join(run, s["session"], f"{s['plan']}_{s['seg']}.csv.obs.csv")
    rows = list(csv.DictReader(open(path)))
    if not rows:
        return rows
    iv = [(_epoch(c[0]) - CONTACT_PAD, _epoch(c[1]) + CONTACT_PAD) for c in (read_contacts() if contacts is None else contacts)]
    nmed = float(np.median([int(r["n_used"]) for r in rows]))
    lv: dict[str, list[float]] = {}
    for r in rows:
        lv.setdefault(r["cond"], []).append(float(r["mean_mA"]))
    lvmed = {k: float(np.median(v)) for k, v in lv.items()}
    for r in rows:
        t1 = float(r["t_unix"])
        t0 = t1 - float(r["wall"])
        if any(t0 < b and t1 > a for a, b in iv):
            r["excl"] = "E5"
        elif abs(float(r["mean_mA"]) - lvmed[r["cond"]]) > LEVTOL:
            r["excl"] = "E4"
        elif int(r["few"]) or r["d"] == "" or int(r["n_used"]) < E1FRAC * nmed:
            r["excl"] = "E1"
        else:
            r["excl"] = ""
    for cond in lvmed:
        ok = [r for r in rows if r["cond"] == cond and r["excl"] == ""]
        if not ok:
            continue
        y = np.array([float(r["d"]) for r in ok])
        med = np.median(y)
        rsd = 1.4826 * np.median(np.abs(y - med))
        if rsd > 0:
            for r, bad in zip(ok, np.abs(y - med) > OUTK * rsd):
                if bad:
                    r["excl"] = "E3"
    return rows


def load_campaign(run: str, contacts: list | None = None) -> dict:
    """Segment table (with status) and observation arrays.  No key material is touched."""
    job, segs = read_job(run), read_segments(run)
    contacts = read_contacts() if contacts is None else contacts
    ref_lib = None
    table, obs = [], []
    for s in job:
        rec = segs.get((s["session"], s["seg"], s["plan"]))
        st = dict(s)
        if rec is None:
            st["status"] = "not_run"
            table.append(st)
            continue
        st |= {"rc": int(rec["rc"]), "throttled": rec["throttled"], "start_utc": rec["start_utc"],
               "end_utc": rec["end_utc"], "temp_end": float(rec["temp_end"]), "openssl": openssl_line(run, s)}
        if ref_lib is None and st["openssl"] != "?":
            ref_lib = st["openssl"]
        ncond = len(json.load(open(os.path.join(HERE, "plans", s["plan"] + ".json")))["conditions"])
        path = os.path.join(run, s["session"], f"{s['plan']}_{s['seg']}.csv.obs.csv")
        if st["rc"] != 0:
            st["status"] = "failed"
        elif int(st["throttled"], 16) != 0:
            st["status"] = "throttled"
        elif st["openssl"] != ref_lib:
            st["status"] = "library_changed"
        elif not os.path.exists(path):
            st["status"] = "no_table"
        else:
            rows = load_segment(run, s, contacts)
            if len(rows) != s["rounds"] * ncond:
                st["status"] = "incomplete"
            else:
                st["status"] = "ok"
                st["n_rows"] = len(rows)
                st["excl"] = {e: sum(r["excl"] == e for r in rows) for e in ("E1", "E3", "E4", "E5")}
                st["paused_s"] = sum(float(r["paused"]) for r in rows)
                st["wall_s"] = sum(float(r["wall"]) for r in rows)
                for r in rows:
                    r["_order"] = (s["order"], int(r["block"]))
                    r["_unit"] = f"{s['session']}/{s['seg']}/{r['cond']}"
                    r["_stage"] = s["stage"]
                    r["_target"] = s["target"]
                obs += rows
        table.append(st)
    return {"segments": table, "obs": obs, "openssl": ref_lib, "contacts": contacts,
            "stage1_marked": os.path.exists(os.path.join(run, "STAGE1_DONE")),
            "done": os.path.exists(os.path.join(run, "DONE"))}


def arrays(obs: list[dict], ring: str, scope: str) -> dict:
    """Usable target observations of one ring in acquisition order; units with < MINUNIT rows are dropped."""
    stages = {"stage1": (1,), "stage2": (2,), "all": (1, 2)}[scope]
    rows = [r for r in obs if r["_target"] and r["input"] == "cpa" and r["ring"] == ring and r["_stage"] in stages
            and r["excl"] == ""]
    cnt: dict[str, int] = {}
    for r in rows:
        cnt[r["_unit"]] = cnt.get(r["_unit"], 0) + 1
    rows = [r for r in rows if cnt[r["_unit"]] >= MINUNIT]
    rows.sort(key=lambda r: r["_order"])
    names = sorted({r["_unit"] for r in rows}, key=lambda u: min(r["_order"] for r in rows if r["_unit"] == u)) if rows else []
    uid = {u: i for i, u in enumerate(names)}
    d = np.array([float(r["d"]) for r in rows])
    G = np.unpackbits(np.frombuffer(bytes.fromhex("".join(r["g"] for r in rows)), dtype=np.uint8)).reshape(len(rows), NB) \
        if rows else np.zeros((0, NB), np.uint8)
    return {"d": d, "G": G, "unit": np.array([uid[r["_unit"]] for r in rows], int), "units": names,
            "session": [r["session"] for r in rows], "temp": np.array([float(r["temp"]) for r in rows]),
            "level": np.array([float(r["level"]) for r in rows]), "floor2": np.array([float(r["floor2"]) for r in rows])}


# ----------------------------------------------------------------------------- estimator
def centre(x: np.ndarray, unit: np.ndarray) -> np.ndarray:
    x = np.asarray(x, float)
    nu = int(unit.max()) + 1 if len(unit) else 0
    cnt = np.bincount(unit, minlength=nu).astype(float)
    if x.ndim == 1:
        return x - (np.bincount(unit, weights=x, minlength=nu) / cnt)[unit]
    sums = np.zeros((nu, x.shape[1]))
    np.add.at(sums, unit, x)
    return x - (sums / cnt[:, None])[unit]


def est_core(d: np.ndarray, G: np.ndarray, unit: np.ndarray) -> dict:
    dc = centre(d, unit)
    gc = centre(2.0 * G - 1.0, unit)
    c = gc.T @ dc
    M = np.stack([gc[:, 8 * j:8 * j + 8].T @ gc[:, 8 * j:8 * j + 8] for j in range(NBYTE)])
    return {"c": c, "M": M, "sdd": float(dc @ dc), "dc": dc, "gc": gc}


def byte_scores(c: np.ndarray, M: np.ndarray) -> np.ndarray:
    """30 x 256 Pearson scores up to the common factor 1/sqrt(sum dc^2)."""
    num = c.reshape(NBYTE, 8) @ EMAT.T
    den = np.sqrt(np.einsum("kb,jbc,kc->jk", EMAT, M, EMAT))
    return num / den


def summarise(c: np.ndarray, M: np.ndarray) -> dict:
    vhat = (c < 0).astype(np.uint8)
    am = byte_scores(c, M).argmax(axis=1)
    return {"vhat": np.packbits(vhat).tobytes().hex(), "argmax": bytes(int(k) for k in am).hex()}


def unit_sd(dc: np.ndarray, unit: np.ndarray) -> float:
    nu = int(unit.max()) + 1
    cnt = np.bincount(unit, minlength=nu)
    ss = np.bincount(unit, weights=dc * dc, minlength=nu)
    return float(np.sqrt(np.mean(ss / (cnt - 1))))


def acf(x: np.ndarray, unit: np.ndarray, lags: int = 10) -> list[float]:
    out = []
    v = float(x @ x)
    for k in range(1, lags + 1):
        same = unit[:-k] == unit[k:]
        out.append(float((x[:-k][same] * x[k:][same]).sum() / v) if v > 0 else float("nan"))
    return out


def kk_slope(obs: list[dict], rng: np.random.Generator, B: int = 4000) -> dict:
    rows = [r for r in obs if r["input"] == "kk" and r["excl"] == ""]
    if len(rows) < 8:
        return {"n": len(rows)}
    d = np.array([float(r["d"]) for r in rows])
    h = np.array([float(r["dhd"]) for r in rows])
    s = float(d.mean() / h.mean())
    idx = rng.integers(0, len(d), size=(B, len(d)))
    bs = d[idx].mean(axis=1) / h[idx].mean(axis=1)
    per = {}
    for sess in sorted({r["session"] for r in rows}):
        m = np.array([r["session"] == sess for r in rows])
        per[sess] = float(d[m].mean() / h[m].mean())
    return {"n": len(rows), "s_mA_per_bit": s, "s_ci95": np.percentile(bs, [2.5, 97.5]).tolist(), "s_boot_sd": float(bs.std()),
            "contrast_mA": float(d.mean()), "dhd_mean": float(h.mean()), "sd_d": float(d.std(ddof=1)), "per_session": per,
            "_boot": bs}


def phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def predict(s: float, sd: float, n: int, nu: int) -> dict:
    """Accuracy predicted by the first-order model from the known-key slope s and the blind noise sd."""
    noise2 = max(sd * sd - s * s, 1e-12)
    z = s * math.sqrt(max(n - nu, 1)) / math.sqrt(noise2)
    a = phi(z)
    return {"z_bit": z, "acc": a, "p_byte_rank1": a ** 8, "exp_rank1_of_30": 30 * a ** 8}


def estimate(run: str, contacts: list | None = None) -> dict:
    camp = load_campaign(run, contacts)
    rng = np.random.default_rng(0x12E57)
    kk = kk_slope(camp["obs"], rng)
    kk_boot = kk.pop("_boot", None)
    out = {"schema": "homard-v12-est-2", "run": os.path.basename(os.path.normpath(run)), "openssl": camp["openssl"],
           "contacts": camp["contacts"],
           "stage1_marked": camp["stage1_marked"], "done": camp["done"],
           "segments": camp["segments"], "kk": kk, "scopes": {}}
    for ring, scope in SCOPES:
        A = arrays(camp["obs"], ring, scope)
        n = len(A["d"])
        key = f"{ring}/{scope}"
        if n < 200:
            out["scopes"][key] = {"n": n}
            continue
        e = est_core(A["d"], A["G"], A["unit"])
        sd = unit_sd(e["dc"], A["unit"])
        nu = len(A["units"])
        rec = {"n": n, "n_units": nu, "sd_d": sd, "mean_d": float(A["d"].mean()),
               "mean_d_se": float(A["d"].std(ddof=1) / math.sqrt(n)), "sdd": e["sdd"],
               "floor": float(np.sqrt(A["floor2"].mean())), "level_mean": float(A["level"].mean()),
               "temp_mean": float(A["temp"].mean()), "acf_d": acf(e["dc"], A["unit"]),
               "c": e["c"].tolist(), "M": e["M"].tolist()} | summarise(e["c"], e["M"])
        if "s_mA_per_bit" in kk:
            rec["predicted"] = predict(kk["s_mA_per_bit"], sd, n, nu)
            pa = np.array([predict(float(b), sd, n, nu)["acc"] for b in kk_boot])
            draws_bits = rng.binomial(NB, pa) / NB
            draws_r1 = rng.binomial(NBYTE, pa ** 8)
            rec["predicted"] |= {"acc_pi95": np.percentile(draws_bits, [2.5, 97.5]).tolist(),
                                 "rank1_pi95": np.percentile(draws_r1, [2.5, 97.5]).tolist()}
        pref = {}
        for m in [g for g in GRID if g < n] + [n]:
            ep = est_core(A["d"][:m], A["G"][:m], A["unit"][:m])
            pu = int(A["unit"][:m].max()) + 1
            pref[str(m)] = {"c": ep["c"].tolist(), "M": ep["M"].tolist(), "n_units": pu} | summarise(ep["c"], ep["M"])
            if "s_mA_per_bit" in kk:
                pref[str(m)]["pred_acc"] = predict(kk["s_mA_per_bit"], sd, m, pu)["acc"]
        rec["prefix"] = pref
        out["scopes"][key] = rec
    return out


def canon(est: dict) -> str:
    return json.dumps(est, sort_keys=True, separators=(",", ":"))


# ----------------------------------------------------------------------------- scoring (keys)
def vbits(v: bytes) -> np.ndarray:
    return np.unpackbits(np.frombuffer(v, dtype=np.uint8))


def rank_table(c: np.ndarray, M: np.ndarray) -> np.ndarray:
    sc = byte_scores(c, M)
    return 1 + (sc[:, None, :] > sc[:, :, None]).sum(axis=2)          # [j, k] = rank of hypothesis k for byte j


def score_vec(c: np.ndarray, M: np.ndarray, V: bytes) -> dict:
    vb = vbits(V)
    ok = (c < 0).astype(np.uint8) == vb
    rk = rank_table(c, M)[np.arange(NBYTE), np.frombuffer(V, dtype=np.uint8)]
    return {"acc": float(ok.mean()), "n_bits_ok": int(ok.sum()), "ranks": rk.tolist(), "n_rank1": int((rk == 1).sum()),
            "n_rank_le4": int((rk <= 4).sum()), "n_rank_le16": int((rk <= 16).sum()), "median_rank": float(np.median(rk)),
            "mean_log2_rank": float(np.log2(rk).mean()), "bytes_all_bits_ok": int(ok.reshape(NBYTE, 8).all(axis=1).sum())}


def shift_null(e: dict, unit: np.ndarray, M: np.ndarray, V: bytes, K: int, rng: np.random.Generator) -> dict:
    """Within-segment circular shifts of d against G: K replicates of (accuracy, mean log2 rank, rank-1 count)."""
    C = np.zeros((K, NB))
    for u in range(int(unit.max()) + 1):
        m = unit == u
        n = int(m.sum())
        cc = np.fft.irfft(np.fft.rfft(e["dc"][m])[:, None] * np.conj(np.fft.rfft(e["gc"][m], axis=0)), n=n, axis=0)
        lo = min(10, n // 4)
        C += cc[rng.integers(lo, n - lo + 1, size=K)]
    vb = vbits(V)
    acc = ((C < 0) == vb.astype(bool)).mean(axis=1)
    den = np.sqrt(np.einsum("kb,jbc,kc->jk", EMAT, M, EMAT))
    vby = np.frombuffer(V, dtype=np.uint8)
    lr = np.zeros(K)
    r1 = np.zeros(K, int)
    for j in range(NBYTE):
        sc = C[:, 8 * j:8 * j + 8] @ EMAT.T / den[j]
        rk = 1 + (sc > sc[:, [vby[j]]]).sum(axis=1)
        lr += np.log2(rk)
        r1 += rk == 1
    return {"acc": acc, "mlr": lr / NBYTE, "r1": r1}


def pval_ge(null: np.ndarray, obs: float) -> float:
    return float((np.sum(null >= obs) + 1) / (len(null) + 1))


def pval_le(null: np.ndarray, obs: float) -> float:
    return float((np.sum(null <= obs) + 1) / (len(null) + 1))


def binom_sf(k: int, n: int, p: float = 0.5) -> float:
    from scipy.stats import binom
    return float(binom.sf(k - 1, n, p))


def holm(ps: dict) -> dict:
    items = sorted(ps.items(), key=lambda kv: kv[1])
    out, run = {}, 0.0
    for i, (k, p) in enumerate(items):
        run = max(run, min(1.0, (len(items) - i) * p))
        out[k] = run
    return out


def corr(x, y):
    x = x - x.mean()
    y = y - y.mean()
    den = math.sqrt(float((x * x).sum() * (y * y).sum()))
    return float((x * y).sum() / den) if den > 0 else 0.0


def association(A: dict, e: dict, V: bytes) -> dict:
    x = (2.0 * (A["G"] ^ vbits(V)) - 1.0)
    h = x.sum(axis=1)
    hc = centre(h, A["unit"])
    zs, ws, per = [], [], {}
    for u in range(len(A["units"])):
        m = A["unit"] == u
        r = corr(e["dc"][m], hc[m])
        zs.append(math.atanh(max(min(r, 0.999999), -0.999999)))
        ws.append(int(m.sum()) - 3)
    z = float(np.average(zs, weights=ws))
    sess = np.array(A["session"])
    for s in sorted(set(A["session"])):
        m = sess == s
        per[s] = {"n": int(m.sum()), "rho": corr(e["dc"][m], hc[m]), "sd_d": float(e["dc"][m].std(ddof=1)),
                  "slope_uA": 1e3 * float((e["dc"][m] @ hc[m]) / (hc[m] @ hc[m]))}
    return {"rho": math.tanh(z), "z_stat": z * math.sqrt(sum(ws)), "slope_uA_per_bit": 1e3 * float((e["dc"] @ hc) / (hc @ hc)),
            "per_session": per}


def heterogeneity(e: dict, V: bytes, sd: float) -> dict:
    """Per-bit slope estimates and their homogeneity.  With balanced inputs the +-1 coded bits of G have pairwise
    correlation -1/239, so the marginal slope of bit b is expected to be s * f_b with
    f_b = 1 + (1 - sgn_b * sum(sgn)) / 239; homogeneity is tested on the slopes divided by f_b."""
    sgn = 1.0 - 2.0 * vbits(V)
    ssq = (e["gc"] ** 2).sum(axis=0)
    f = 1.0 + (1.0 - sgn * sgn.sum()) / (NB - 1)
    sb = e["c"] * sgn / ssq / f                               # per-bit slope estimate, mA/bit
    se = sd / np.sqrt(ssq) / f
    w = 1 / se ** 2
    mean = float((sb * w).sum() / w.sum())
    Q = float((((sb - mean) / se) ** 2).sum())
    from scipy.stats import chi2
    grp = {"byte": {str(j): float(sb[8 * j:8 * j + 8].mean()) for j in range(NBYTE)},
           "bit_in_byte": {str(b): float(sb[b::8].mean()) for b in range(8)},
           "region": {k: float(np.concatenate([sb[8 * j:8 * j + 8] for j in r]).mean()) for k, r in REGIONS.items()},
           "half": {"G[0..14] (AAD)": float(sb[:120].mean()), "G[15..29] (CT)": float(sb[120:].mean())}}
    return {"mean_uA": 1e3 * mean, "se_bit_uA": 1e3 * float(se.mean()), "sd_bits_uA": 1e3 * float(sb.std(ddof=1)),
            "Q": Q, "dof": NB - 1, "p_Q": float(chi2.sf(Q, NB - 1)),
            "frac_negative": float((sb < 0).mean()),
            "groups_uA": {g: {k: 1e3 * v for k, v in d.items()} for g, d in grp.items()},
            "se_group_uA": {"byte": 1e3 * float(se.mean() / math.sqrt(8)), "bit_in_byte": 1e3 * float(se.mean() / math.sqrt(30)),
                            "half": 1e3 * float(se.mean() / math.sqrt(120))}}


def subsample_curve(e: dict, V: bytes, n_tot: int, rng: np.random.Generator, reps: int = 200) -> dict:
    """Descriptive: accuracy and all-bits-correct byte count over random subsets (without replacement)."""
    vb = vbits(V).astype(bool)
    out = {}
    for m in [g for g in GRID if g < n_tot]:
        acc, r1 = np.zeros(reps), np.zeros(reps)
        for r in range(reps):
            idx = rng.choice(n_tot, size=m, replace=False)
            ok = ((e["gc"][idx].T @ e["dc"][idx]) < 0) == vb
            acc[r] = ok.mean()
            r1[r] = ok.reshape(NBYTE, 8).all(axis=1).sum()
        out[str(m)] = {"acc_mean": float(acc.mean()), "acc_q05_q95": np.percentile(acc, [5, 95]).tolist(),
                       "bytes_ok_mean": float(r1.mean()), "bytes_ok_q05_q95": np.percentile(r1, [5, 95]).tolist()}
    return out


def load_keys(keydir: str, cand: str = "gcm35") -> dict:
    sys.path.insert(0, os.path.join(HERE, "..", "crypto_cpa_v8"))
    import analyze8 as a8
    files = sorted(glob.glob(os.path.join(keydir, "**", "*.key.json"), recursive=True))
    files = [f for f in files if "kkw_" not in os.path.basename(f)]
    if not files:
        raise SystemExit("no target key file found")
    seen = set()
    for f in files:
        k = json.load(open(f))
        vs, vp = a8.partner(cand, bytes.fromhex(k["K_S"])), a8.partner(cand, bytes.fromhex(k["K_P"]))
        assert vs.hex() == k["V_S"] and vp.hex() == k["V_P"], f"{f}: independent V != worker V"
        seen.add((vs, vp))
    if len(seen) != 1:
        raise SystemExit("target key files disagree")
    vs, vp = next(iter(seen))
    return {"S": vs, "P": vp, "n_files": len(files), "partner": a8.partner}


def score(run: str, est_path: str, keydir: str, K: int, reps: int = 200) -> dict:
    committed = json.load(open(est_path))
    est = estimate(run, committed["contacts"])           # the contact list of the committed estimate
    if canon(est) != canon(committed):
        raise SystemExit("recomputed estimate differs from the committed EST.json: refusing to score")
    keys = load_keys(keydir)
    camp = load_campaign(run, committed["contacts"])
    rng = np.random.default_rng(0x12C0DE)
    res = {"schema": "homard-v12-score-1", "est_sha256": hashlib.sha256(open(est_path, "rb").read()).hexdigest(),
           "K": K, "key_files_checked": keys["n_files"], "scopes": {}, "kk": est["kk"]}
    wrong = [keys["partner"]("gcm35", rng.bytes(16)) for _ in range(10000)]
    wb = np.stack([vbits(v) for v in wrong]).astype(bool)
    wby = np.stack([np.frombuffer(v, dtype=np.uint8) for v in wrong])
    nulls = {}
    for ring, scope in SCOPES:
        key = f"{ring}/{scope}"
        E = est["scopes"][key]
        if "c" not in E:
            res["scopes"][key] = {"n": E["n"]}
            continue
        A = arrays(camp["obs"], ring, scope)
        e = est_core(A["d"], A["G"], A["unit"])
        c, M, V = e["c"], e["M"], keys[ring]
        r = {"n": E["n"], "n_units": E["n_units"], "sd_d": E["sd_d"]} | score_vec(c, M, V)
        r["binom_p_acc"] = binom_sf(r["n_bits_ok"], NB)
        r["binom_p_rank1"] = binom_sf(r["n_rank1"], NBYTE, 1 / 256) if r["n_rank1"] > 0 else 1.0
        nl = shift_null(e, A["unit"], M, V, K, rng)
        nulls[key] = nl
        r["shift_null"] = {"p_acc": pval_ge(nl["acc"], r["acc"]), "p_mlr": pval_le(nl["mlr"], r["mean_log2_rank"]),
                           "p_rank1": pval_ge(nl["r1"], r["n_rank1"]),
                           "acc_mean_sd": [float(nl["acc"].mean()), float(nl["acc"].std())],
                           "mlr_mean_sd": [float(nl["mlr"].mean()), float(nl["mlr"].std())],
                           "acc_max": float(nl["acc"].max()), "rank1_max": int(nl["r1"].max())}
        vhat = (c < 0)
        wacc = (wb == vhat).mean(axis=1)
        rt = rank_table(c, M)
        wmlr = np.log2(rt[np.arange(NBYTE)[None, :], wby]).mean(axis=1)
        r["wrong_keys"] = {"n": len(wrong), "acc_mean_sd": [float(wacc.mean()), float(wacc.std())], "acc_max": float(wacc.max()),
                           "true_rank_by_acc": int(1 + (wacc >= r["acc"]).sum()),
                           "mlr_mean_sd": [float(wmlr.mean()), float(wmlr.std())],
                           "true_rank_by_mlr": int(1 + (wmlr <= r["mean_log2_rank"]).sum())}
        other = keys["P" if ring == "S" else "S"]
        agree = float((vbits(V) == vbits(other)).mean())
        cross = score_vec(c, M, other)
        r["cross_key"] = {"acc": cross["acc"], "mean_log2_rank": cross["mean_log2_rank"], "n_rank1": cross["n_rank1"],
                          "bit_agreement_between_keys": agree,
                          "acc_expected_if_own_key_only": r["acc"] * agree + (1 - r["acc"]) * (1 - agree)}
        r["association"] = association(A, e, V)
        xo = centre((2.0 * (A["G"] ^ vbits(other)) - 1.0).sum(axis=1), A["unit"])
        xs = centre((2.0 * (A["G"] ^ vbits(V)) - 1.0).sum(axis=1), A["unit"])
        r["cross_key"] |= {"rho_other_key": corr(e["dc"], xo), "rho_predicted": r["association"]["rho"] * corr(xs, xo)}
        r["heterogeneity"] = heterogeneity(e, V, E["sd_d"])
        if "predicted" in E:
            p = E["predicted"]
            r["prediction"] = p | {"acc_in_pi95": bool(p["acc_pi95"][0] <= r["acc"] <= p["acc_pi95"][1]),
                                   "rank1_in_pi95": bool(p["rank1_pi95"][0] <= r["n_rank1"] <= p["rank1_pi95"][1])}
        r["convergence"] = {m: score_vec(np.array(pe["c"]), np.array(pe["M"]), V) | {"pred_acc": pe.get("pred_acc")}
                            for m, pe in E["prefix"].items()}
        for m in r["convergence"].values():
            del m["ranks"]
        if reps:
            r["subsample"] = subsample_curve(e, V, E["n"], rng, reps)
        res["scopes"][key] = r
    # ---- stage-1 confirmatory family (two keys pooled)
    if "S/stage1" in nulls and "P/stage1" in nulls:
        s, p = res["scopes"]["S/stage1"], res["scopes"]["P/stage1"]
        acc = 0.5 * (s["acc"] + p["acc"])
        mlr = 0.5 * (s["mean_log2_rank"] + p["mean_log2_rank"])
        n_acc = 0.5 * (nulls["S/stage1"]["acc"] + nulls["P/stage1"]["acc"])
        n_mlr = 0.5 * (nulls["S/stage1"]["mlr"] + nulls["P/stage1"]["mlr"])
        raw = {"C1_bits": pval_ge(n_acc, acc), "C2_bytes": pval_le(n_mlr, mlr)}
        hp = holm(raw)
        each = s["shift_null"]["p_acc"] < 0.05 and p["shift_null"]["p_acc"] < 0.05 and s["acc"] > 0.5 and p["acc"] > 0.5
        res["stage1_confirmatory"] = {
            "complete": bool(est["stage1_marked"]),
            "pooled_acc": acc, "pooled_bits_ok": s["n_bits_ok"] + p["n_bits_ok"], "pooled_mean_log2_rank": mlr,
            "pooled_rank1_of_60": s["n_rank1"] + p["n_rank1"], "p_raw": raw, "p_holm": hp,
            "binom_p_pooled_bits": binom_sf(s["n_bits_ok"] + p["n_bits_ok"], 2 * NB),
            "each_key_acc_p_lt_0.05": bool(each),
            "C1_established": bool(hp["C1_bits"] < 0.05 and each), "C2_established": bool(hp["C2_bytes"] < 0.05),
            "stop_rule_futility": bool(raw["C1_bits"] >= 0.05)}
    tgt = [s for s in est["segments"] if s["target"] and s["status"] != "not_run"]
    bad = [s for s in tgt if s["status"] != "ok"]
    sd1 = [est["scopes"][k]["sd_d"] for k in ("S/stage1", "P/stage1") if "sd_d" in est["scopes"][k]]
    res["quality"] = {"target_segments_run": len(tgt), "target_segments_not_ok": len(bad),
                      "not_ok": [[s["session"], s["seg"], s["status"]] for s in bad],
                      "pause_fraction": float(sum(s.get("paused_s", 0) for s in tgt) / max(sum(s.get("wall_s", 0) + s.get("paused_s", 0) for s in tgt), 1e-9)),
                      "stage1_sd_d": float(np.mean(sd1)) if sd1 else None,
                      "any_throttle_flag": bool(any(s["status"] == "throttled" for s in est["segments"])),
                      "stop_rule_quality": bool((sd1 and np.mean(sd1) > 0.40) or (tgt and len(bad) / len(tgt) > 0.20)
                                                or any(s["status"] == "throttled" for s in est["segments"]))}
    return res


def report(res: dict) -> str:
    L = []
    for key, r in res["scopes"].items():
        if "acc" not in r:
            L.append(f"{key}: n = {r['n']} (not analysed)")
            continue
        p = r.get("prediction", {})
        L.append(f"{key}: N {r['n']} ({r['n_units']} segments), sd_d {r['sd_d']:.3f} mA | bit accuracy {r['acc']:.4f} "
                 f"({r['n_bits_ok']}/240; predicted {p.get('acc', float('nan')):.3f}, PI95 {p.get('acc_pi95')}) "
                 f"shift-null p {r['shift_null']['p_acc']:.2g} | bytes rank 1: {r['n_rank1']}/30 (PI95 {p.get('rank1_pi95')}), "
                 f"rank<=4: {r['n_rank_le4']}, median rank {r['median_rank']:.0f}, mean log2 rank {r['mean_log2_rank']:.2f} "
                 f"(null {r['shift_null']['mlr_mean_sd'][0]:.2f}) | rho {r['association']['rho']:.3f}, "
                 f"slope {r['association']['slope_uA_per_bit']:.2f} uA/bit | cross-key acc {r['cross_key']['acc']:.3f} "
                 f"| wrong-key acc {r['wrong_keys']['acc_mean_sd'][0]:.3f}+-{r['wrong_keys']['acc_mean_sd'][1]:.3f}")
    if "stage1_confirmatory" in res:
        c = res["stage1_confirmatory"]
        L.append(f"STAGE 1 (complete={c['complete']}): pooled bit accuracy {c['pooled_acc']:.4f} ({c['pooled_bits_ok']}/480), "
                 f"rank-1 bytes {c['pooled_rank1_of_60']}/60, Holm p C1 {c['p_holm']['C1_bits']:.2g} C2 {c['p_holm']['C2_bytes']:.2g} "
                 f"-> C1 {'ESTABLISHED' if c['C1_established'] else 'not established'}, "
                 f"C2 {'ESTABLISHED' if c['C2_established'] else 'not established'}")
    q = res["quality"]
    L.append(f"quality: {q['target_segments_run']} target segments run, {q['target_segments_not_ok']} not ok, pause fraction "
             f"{q['pause_fraction']:.3f}, stop rule quality={q['stop_rule_quality']}")
    if res.get("kk", {}).get("s_mA_per_bit") is not None:
        L.append(f"known-key slope {1e3 * res['kk']['s_mA_per_bit']:.2f} uA/bit, CI95 "
                 f"[{1e3 * res['kk']['s_ci95'][0]:.2f}, {1e3 * res['kk']['s_ci95'][1]:.2f}] ({res['kk']['n']} rounds)")
    return "\n".join(L)


def blind_report(est: dict) -> str:
    L = [f"run {est['run']}  openssl: {est['openssl']}  stage1_marked={est['stage1_marked']} done={est['done']}"]
    st: dict[str, int] = {}
    for s in est["segments"]:
        st[s["status"]] = st.get(s["status"], 0) + 1
    L.append(f"segments: {st}")
    if "s_mA_per_bit" in est["kk"]:
        L.append(f"known-key slope {1e3 * est['kk']['s_mA_per_bit']:.2f} uA/bit CI95 "
                 f"[{1e3 * est['kk']['s_ci95'][0]:.2f}, {1e3 * est['kk']['s_ci95'][1]:.2f}] ({est['kk']['n']} rounds)")
    for key, r in est["scopes"].items():
        if "c" not in r:
            L.append(f"{key}: n = {r['n']}")
            continue
        p = r.get("predicted", {})
        L.append(f"{key}: N {r['n']} ({r['n_units']} segments) sd_d {r['sd_d']:.4f} floor {r['floor']:.3f} mean_d {r['mean_d']:+.4f}"
                 f"+-{r['mean_d_se']:.4f} acf1 {r['acf_d'][0]:+.3f} level {r['level_mean']:.1f} mA temp {r['temp_mean']:.1f} C | "
                 f"predicted accuracy {p.get('acc', float('nan')):.3f} PI95 {p.get('acc_pi95')}, rank-1 bytes PI95 {p.get('rank1_pi95')}")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("estimate")
    a.add_argument("run")
    a.add_argument("--out", required=True)
    b = sub.add_parser("score")
    b.add_argument("run")
    b.add_argument("--est", required=True)
    b.add_argument("--keys", required=True)
    b.add_argument("--out", required=True)
    b.add_argument("--K", type=int, default=10000)
    b.add_argument("--reps", type=int, default=200, help="subsample replicates of the descriptive convergence bands")
    args = ap.parse_args()
    if args.cmd == "estimate":
        est = estimate(args.run)
        with open(args.out, "w") as fh:
            fh.write(canon(est))
        print(blind_report(est))
        print("EST sha256", hashlib.sha256(open(args.out, "rb").read()).hexdigest())
        return 0
    res = score(args.run, args.est, args.keys, args.K, args.reps)
    with open(args.out, "w") as fh:
        json.dump(res, fh, indent=1, default=float)
    print(report(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
