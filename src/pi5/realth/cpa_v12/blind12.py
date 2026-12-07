#!/usr/bin/env python3
"""HOMARD V12 blind per-segment quality table from reduced tables (no key, no association).

    blind12.py TABLES_DIR [--last N]
"""
from __future__ import annotations

import argparse

import numpy as np

import rank12 as R


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--last", type=int, default=12)
    a = ap.parse_args()
    job, segs = R.read_job(a.run), R.read_segments(a.run)
    done = [s for s in job if (s["session"], s["seg"], s["plan"]) in segs]
    print(f"{len(done)} of {len(job)} segments run; target {sum(s['target'] for s in done)} of {sum(s['target'] for s in job)}")
    rows_all = []
    for s in done:
        rec = segs[(s["session"], s["seg"], s["plan"])]
        try:
            rows = R.load_segment(a.run, s)
        except FileNotFoundError:
            rows = []
        rows_all.append((s, rec, rows))
    print("seg        plan         rc thr   end_utc               n   excl  n_used(med/min)  sd_d S / P     level   temp_end pause_s wall/run")
    for s, rec, rows in rows_all[-a.last:]:
        ok = [r for r in rows if r["excl"] == ""]
        sd = []
        for ring in ("S", "P"):
            d = np.array([float(r["d"]) for r in ok if r["ring"] == ring])
            sd.append(f"{d.std(ddof=1):.3f}" if len(d) > 2 else "  -  ")
        nu = [int(r["n_used"]) for r in rows] or [0]
        print(f"{s['session']}/{s['seg']:4s} {s['plan']:12s} {rec['rc']:>2s} {rec['throttled']:5s} {rec['end_utc']} {len(rows):4d} {len(rows) - len(ok):4d}  "
              f"{int(np.median(nu)):5d}/{min(nu):5d}     {sd[0]} / {sd[1]}  {np.mean([float(r['level']) for r in ok]) if ok else 0:7.1f}  "
              f"{rec['temp_end']:>6s}  {sum(float(r['paused']) for r in rows):6.0f}  {np.mean([float(r['wall']) for r in rows]) if rows else 0:6.3f}")
    tgt = [(s, rows) for s, _, rows in rows_all if s["target"]]
    print("sd_d by quarter of each target segment (ring S | ring P), rows not excluded:")
    for s, rows in tgt[-a.last:]:
        out = []
        for ring in ("S", "P"):
            rr = sorted((r for r in rows if r["excl"] == "" and r["ring"] == ring), key=lambda r: int(r["block"]))
            d = np.array([float(r["d"]) for r in rr])
            if len(d) >= 16:
                out.append(" ".join(f"{q.std(ddof=1):.3f}" for q in np.array_split(d - d.mean(), 4)))
        print(f"  {s['session']}/{s['seg']}: " + " | ".join(out))
    for ring in ("S", "P"):
        v = []
        for s, rows in tgt:
            d = np.array([float(r["d"]) for r in rows if r["excl"] == "" and r["ring"] == ring])
            if len(d) > 20:
                v.append(d.var(ddof=1))
        if v:
            print(f"ring {ring}: {len(v)} segments, pooled sd_d {np.sqrt(np.mean(v)):.4f} mA (per-segment sd {np.sqrt(min(v)):.3f}..{np.sqrt(max(v)):.3f})")
    kk = [r for s, _, rows in rows_all if not s["target"] for r in rows if r["excl"] == ""]
    if kk:
        d = np.array([float(r["d"]) for r in kk]); h = np.array([float(r["dhd"]) for r in kk])
        print(f"known-key: {len(kk)} runs, contrast {d.mean():+.3f} mA, slope {1e3 * d.mean() / h.mean():.2f} uA/bit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
