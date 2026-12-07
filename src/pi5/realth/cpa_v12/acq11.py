#!/usr/bin/env python3
"""HOMARD V11 rail acquisition driver: A0 (V8 design) vs A1 (V10 optimised) under KEY-INDEPENDENT inputs.

uid 1000, the unmodified V10 worker binary (cpaveh10_sys / cpaveh10_30, sha256 recorded by the job script),
published synthetic keys derived from the worker seed.  One invocation = one plan, one worker process (one key
pair K_S / K_P), one session segment.

Plan JSON:
  {"worker_args": "--vehicle gcm --mmax 32768", "duration": 1.0, "preroll": 0.25,
   "conditions": [{"name": "A0S", "m": 8192,  "ring": "S", "input": "cpa"},
                  {"name": "A1S", "m": 32768, "ring": "S", "input": "cpa", "mode": "alt", "half_ms": 200},
                  {"name": "K1S", "m": 32768, "ring": "S", "input": "kk",  "mode": "alt", "half_ms": 200}, ...]}

  input "cpa"  (default)  per round the DRIVER draws a uniformly random balanced G from its own RNG (seeded from
               --gseed, never from the key); the pair is (G, ~G).  Every cpa condition of the round gets the same
               pair.  Nothing key-derived is written to the CSV for these rows (hd fields left empty).
  input "kk"   V10 known-key positive control: the worker's `design` (G_lo near V_S, G_hi = ~G_lo).  Analysed
               separately; never used as evidence of key-independent discrimination.
  mode "block" (default)  two blocks per round, members in random order, each `preroll` unsampled + `duration`
               sampled (A0 = the V8 measurement design).
  mode "alt"   one run per round: `preroll` + 2 x `duration` sampled; the worker alternates the two inputs every
               half_ms on its own clock, ABBA or BAAB at random, level-0 member at random (A1 = V10 huge_a200).

Keys: the worker's `info` reply (K_S, K_P, V_S, V_P) is written ONLY to <out>.key.json (mode 0600); the meta file
and the CSV carry no key material.  Every ADC read is stored with start/end time on the worker clock in <out>.raw
(float64 triples: start s, end s, mA), as V10.
"""
from __future__ import annotations

import argparse
import array
import csv
import json
import os
import random
import sys
import time
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from v10lib import PMU_KEYS, Worker, balanced, mean_sd, read_temp, sample_raw, williams  # noqa: E402

KEYF = ("K_S", "K_P", "V_S", "V_P")
FIELDS = ["session", "seg", "round", "slot", "cond", "input", "member", "mode", "m", "ring", "g_hex",
          "half_us", "pat", "lvl0", "hd_S", "hd_P", "hd_S1", "hd_P1",
          "mean_mA", "std_mA", "n", "raw_off", "raw_n", "temp0_C", "temp_C", "win_s", "wall_s", "ops",
          "t_mono0", "t_mono1", "t_unix", "paused_s", "block", "prev_cond"]
FIELDS += [f"v_{k}" for k in PMU_KEYS]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--binary", required=True)
    ap.add_argument("--plan", required=True)
    ap.add_argument("--session", required=True)
    ap.add_argument("--seg", default="0")
    ap.add_argument("--rounds", type=int, required=True)
    ap.add_argument("--seed", type=lambda s: int(s, 0), required=True, help="worker seed (fixes K_S, K_P)")
    ap.add_argument("--gseed", type=lambda s: int(s, 0), required=True, help="driver seed (inputs, orders)")
    ap.add_argument("--pause-temp", type=float, default=65.5)
    ap.add_argument("--resume-temp", type=float, default=58.0)
    ap.add_argument("--max-temp", type=float, default=79.0)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    if os.geteuid() == 0:
        ap.error("run as the ordinary user")
    plan = json.load(open(args.plan))
    conds: list[dict[str, Any]] = plan["conditions"]
    dur, pre = float(plan.get("duration", 1.0)), float(plan.get("preroll", 0.25))
    rng = random.Random(args.gseed)                 # orders, member order, alt pattern/level
    grng = random.Random(args.gseed ^ 0x5A5A5A5A5A5A)  # public inputs only
    cmd = [args.binary, "worker"] + plan.get("worker_args", "").split() + ["--seed", hex(args.seed)]
    w = Worker(cmd)
    info = dict(w.info)
    keys = {k: info.pop(k) for k in KEYF if k in info}
    kf = args.out + ".key.json"
    fd = os.open(kf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(keys | {"worker_seed": hex(args.seed), "vehicle": info.get("vehicle"), "library": info.get("library")}, fh)
    vlen = int(info["glen"])
    meta: dict[str, Any] = {"schema": "homard-v11-acq-1", "args": vars(args), "plan": plan, "worker_cmd": cmd,
                            "info": info, "uid": os.getuid(), "euid": os.geteuid(),
                            "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    status, block, prev, total_pause, raw_off = "aborted", 0, "", 0.0, 0
    rows = williams(len(conds))
    order_pool: list[list[int]] = []
    t_run0 = time.monotonic()
    try:
        if not (info["layout_S"] and info["layout_P"]):
            raise RuntimeError("layout check failed")
        with open(args.out, "w", newline="") as fh, open(args.out + ".raw", "wb") as rawf:
            wr = csv.DictWriter(fh, fieldnames=FIELDS)
            wr.writeheader()
            for r in range(args.rounds):
                g = balanced(grng, vlen)
                ng = bytes(x ^ 0xFF for x in g)
                pairs = {"cpa": {"G": g.hex(), "N": ng.hex()}}
                if any(c.get("input") == "kk" for c in conds):
                    d = w.cmd("design")
                    pairs["kk"] = {"lo": d["G_lo"], "hi": d["G_hi"]}
                if not order_pool:
                    lab = list(range(len(conds)))
                    rng.shuffle(lab)
                    order_pool = [[lab[x] for x in row] for row in rows]
                    rng.shuffle(order_pool)
                order = order_pool.pop()
                for slot, ci in enumerate(order):
                    c = conds[ci]
                    inp = c.get("input", "cpa")
                    pair = pairs[inp]
                    names = list(pair)                      # cpa: G, N   kk: lo, hi
                    alt = c.get("mode", "block") == "alt"
                    mem = ["alt"] if alt else list(names)
                    rng.shuffle(mem)
                    for mname in mem:
                        paused = 0.0
                        t = read_temp()
                        if t > args.max_temp:
                            raise RuntimeError(f"temperature {t} > {args.max_temp}")
                        if t > args.pause_temp:
                            t0 = time.monotonic()
                            while read_temp() > args.resume_temp:
                                time.sleep(5)
                            paused = time.monotonic() - t0
                            total_pause += paused
                            prev = "PAUSE"
                        wall0 = time.monotonic()
                        temp0 = read_temp()
                        w.cmd(f"ring {c.get('ring', 'S')}")
                        w.cmd(f"m {int(c['m'])}")
                        w.cmd("victim 1")
                        w.cmd("helper mode=none")
                        w.cmd("vcfg")
                        extra: dict[str, Any] = {}
                        if alt:
                            lvl0 = rng.choice(names)
                            lvl1 = names[1] if lvl0 == names[0] else names[0]
                            pat = rng.choice((6, 9))
                            half_us = int(round(float(c["half_ms"]) * 1000))
                            gr = w.cmd(f"galt {pair[lvl0]} {pair[lvl1]} {half_us} {pat}")
                            extra = {"half_us": half_us, "pat": pat, "lvl0": lvl0}
                            if inp == "kk":
                                extra |= {"hd_S": gr["hd_S0"], "hd_P": gr["hd_P0"], "hd_S1": gr["hd_S1"], "hd_P1": gr["hd_P1"]}
                            ghex = pair[lvl0]
                        else:
                            gr = w.cmd("g " + pair[mname])
                            if inp == "kk":
                                extra = {"hd_S": gr["hd_S"], "hd_P": gr["hd_P"]}
                            ghex = pair[mname]
                        st0 = w.cmd("start")
                        try:
                            time.sleep(pre)
                            s0 = w.cmd("snap")
                            tm0 = time.monotonic()
                            ta, tb, v = sample_raw(2 * dur if alt else dur, st0["t0_ns"], None)
                            tm1 = time.monotonic()
                        finally:
                            st = w.cmd("stop")
                        if not st["stable"]:
                            raise RuntimeError("worker unstable")
                        mean, sd = mean_sd(v)
                        buf = array.array("d")
                        for a, b, x in zip(ta, tb, v):
                            buf.extend((a, b, x))
                        buf.tofile(rawf)
                        row = {"session": args.session, "seg": args.seg, "round": r, "slot": slot, "cond": c["name"],
                               "input": inp, "member": mname, "mode": "alt" if alt else "block", "m": c["m"],
                               "ring": c.get("ring", "S"), "g_hex": ghex,
                               "mean_mA": f"{mean:.5f}", "std_mA": f"{sd:.4f}", "n": len(v),
                               "raw_off": raw_off, "raw_n": len(v), "temp0_C": f"{temp0:.2f}", "temp_C": f"{read_temp():.2f}",
                               "win_s": f"{(st['t_ns'] - s0['t_ns']) * 1e-9:.6f}", "wall_s": f"{time.monotonic() - wall0:.4f}",
                               "ops": st["ops"] - s0["ops"], "t_mono0": f"{tm0 - t_run0:.4f}", "t_mono1": f"{tm1 - t_run0:.4f}",
                               "t_unix": f"{time.time():.2f}", "paused_s": f"{paused:.1f}", "block": block, "prev_cond": prev}
                        row.update(extra)
                        for k in PMU_KEYS:
                            row[f"v_{k}"] = st["vpmu"][k] - s0["vpmu"][k]
                        wr.writerow(row)
                        raw_off += len(v)
                        block += 1
                        prev = c["name"]
                fh.flush()
                rawf.flush()
                if r % 10 == 0:
                    print(f"{args.session}/{args.seg} round {r}/{args.rounds} {time.strftime('%H:%M:%S')} "
                          f"temp {read_temp():.1f} paused {total_pause:.0f}s", flush=True)
        status = "complete"
    finally:
        w.close()
        meta.update(status=status, blocks=block, total_pause_s=total_pause, wall_total_s=time.monotonic() - t_run0,
                    ended_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        with open(args.out + ".meta.json", "w") as fh:
            json.dump(meta, fh, indent=1, sort_keys=True, default=str)
    return 0 if status == "complete" else 1


if __name__ == "__main__":
    sys.exit(main())
