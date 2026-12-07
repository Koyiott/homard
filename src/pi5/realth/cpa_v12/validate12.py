#!/usr/bin/env python3
"""HOMARD V12 offline validation of the frozen analysis on simulated campaigns (known truth).

    validate12.py OUTDIR [--jobs 8]

Scenarios (stage-1 size unless stated): null (s = 0) for the false-positive rate of C1/C2 and p-value calibration;
model (s = 2.63 uA/bit, sigma = 0.225) for power and prediction-interval coverage; stress variants (per-bit slope
heterogeneity, AR(1) noise, glitches, failed segments); a few full two-stage campaigns.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SCEN = {
    "null":      (200, ["--s", "0", "--segs2", "0"]),
    "null_ar":   (200, ["--s", "0", "--segs2", "0", "--ar", "0.3"]),
    "null_outl": (200, ["--s", "0", "--segs2", "0", "--outliers", "0.01"]),
    "null_both": (200, ["--s", "0", "--segs2", "0", "--ar", "0.3", "--outliers", "0.01"]),
    "model":     (60,  ["--segs2", "0"]),
    "model_hi":  (30,  ["--segs2", "0", "--s", "3.4e-3"]),
    "hetero":    (30,  ["--segs2", "0", "--cv", "0.5"]),
    "stress":    (30,  ["--segs2", "0", "--ar", "0.3", "--outliers", "0.01", "--fail", "6", "--sigma", "0.27"]),
    "weak":      (30,  ["--segs2", "0", "--s", "1.0e-3"]),
    "full":      (8,   []),
    "full_hi":   (4,   ["--s", "3.4e-3"]),
}


def one(out: str, name: str, i: int, extra: list[str], K: int) -> dict:
    d = os.path.join(out, f"{name}_{i:03d}")
    py = sys.executable
    subprocess.run([py, os.path.join(HERE, "sim12.py"), d, "--seed", str(zlib.crc32(f"{name}|{i}".encode()))] + extra, check=True)
    subprocess.run([py, os.path.join(HERE, "rank12.py"), "estimate", d, "--out", d + ".est.json"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run([py, os.path.join(HERE, "rank12.py"), "score", d, "--est", d + ".est.json", "--keys", os.path.join(d, "keys"),
                    "--out", d + ".res.json", "--K", str(K), "--reps", "0"], check=True, stdout=subprocess.DEVNULL)
    r = json.load(open(d + ".res.json"))
    subprocess.run(["rm", "-rf", d])
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--K", type=int, default=2000)
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    summ = {}
    for name, (n, extra) in SCEN.items():
        if a.only and name not in a.only:
            continue
        with ThreadPoolExecutor(a.jobs) as ex:
            res = list(ex.map(lambda i: one(a.out, name, i, extra, a.K), range(n)))
        c = [r["stage1_confirmatory"] for r in res]
        s = {"runs": n, "extra": " ".join(extra),
             "C1_established": sum(x["C1_established"] for x in c) / n, "C2_established": sum(x["C2_established"] for x in c) / n,
             "C1_raw_p_lt_0.05": sum(x["p_raw"]["C1_bits"] < 0.05 for x in c) / n,
             "C2_raw_p_lt_0.05": sum(x["p_raw"]["C2_bytes"] < 0.05 for x in c) / n,
             "futility_stop": sum(x["stop_rule_futility"] for x in c) / n,
             "pooled_acc_mean": sum(x["pooled_acc"] for x in c) / n,
             "pooled_acc_min_max": [min(x["pooled_acc"] for x in c), max(x["pooled_acc"] for x in c)],
             "pooled_rank1_mean": sum(x["pooled_rank1_of_60"] for x in c) / n,
             "p_C1_deciles": [sorted(x["p_raw"]["C1_bits"] for x in c)[int(q * (n - 1) / 10)] for q in range(11)]}
        for key in ("S/stage1", "P/stage1", "S/all"):
            rr = [r["scopes"][key] for r in res if "acc" in r["scopes"].get(key, {})]
            if not rr:
                continue
            s[key] = {"acc_mean": sum(x["acc"] for x in rr) / len(rr), "pred_acc_mean": sum(x["prediction"]["acc"] for x in rr) / len(rr),
                      "acc_in_pi95": sum(x["prediction"]["acc_in_pi95"] for x in rr) / len(rr),
                      "rank1_mean": sum(x["n_rank1"] for x in rr) / len(rr), "rank1_min_max": [min(x["n_rank1"] for x in rr), max(x["n_rank1"] for x in rr)],
                      "rank1_in_pi95": sum(x["prediction"]["rank1_in_pi95"] for x in rr) / len(rr),
                      "mlr_mean": sum(x["mean_log2_rank"] for x in rr) / len(rr),
                      "cross_acc_mean": sum(x["cross_key"]["acc"] for x in rr) / len(rr),
                      "hetero_p_lt_0.05": sum(x["heterogeneity"]["p_Q"] < 0.05 for x in rr) / len(rr),
                      "sd_d_mean": sum(x["sd_d"] for x in rr) / len(rr)}
        summ[name] = s
        print(name, json.dumps(s), flush=True)
        json.dump(summ, open(os.path.join(a.out, "validation12.json"), "w"), indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
