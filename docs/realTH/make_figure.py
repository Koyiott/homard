#!/usr/bin/env python3
"""Draws docs/realTH/v12_convergence.png from evidence/final/RESULTS.json (no other input)."""
import json, os
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

H = os.path.dirname(os.path.abspath(__file__))
r = json.load(open(os.path.join(H, "evidence/final/RESULTS.json")))["scopes"]["S/all"]
conv = {int(k): v for k, v in r["convergence"].items()}
sub = {int(k): v for k, v in r["subsample"].items()}
N = sorted(conv)
fig, ax = plt.subplots(1, 2, figsize=(11, 4), dpi=150)
a = ax[0]
ns = sorted(sub)
a.fill_between(ns, [sub[n]["acc_q05_q95"][0] for n in ns], [sub[n]["acc_q05_q95"][1] for n in ns],
               color="#2a6fbb", alpha=0.18, lw=0, label="random subsets, 5-95 %")
a.plot(N, [conv[n]["acc"] for n in N], "o-", color="#2a6fbb", ms=4, label="measured (acquisition order)")
a.plot(N, [conv[n]["pred_acc"] for n in N], "--", color="#555555", label="predicted, equal leak per bit")
a.axhline(0.5, color="#bb3333", lw=1, ls=":", label="chance")
a.set_xscale("log"); a.set_ylim(0.45, 1.0)
a.set_xlabel("observations on one sealed key"); a.set_ylabel("key-derived bits ranked correctly (of 240)")
a.set_title("Bit accuracy vs. number of observations"); a.legend(frameon=False, fontsize=8, loc="upper left")
b = ax[1]
ranks = r["ranks"]
col = ["#2a6fbb" if i < 15 else "#e08a1e" for i in range(30)]
b.bar(range(30), ranks, color=col)
b.set_yscale("log"); b.set_ylim(0.8, 400)
b.axhline(128.5, color="#bb3333", lw=1, ls=":")
b.text(-0.6, 140, "chance (mean rank 128.5)", ha="left", va="bottom", fontsize=8, color="#bb3333")
b.set_xlabel("byte of V  (blue: faces AAD bytes, orange: faces ciphertext bytes)")
b.set_ylabel("rank of the true byte value (1 = best of 256)")
b.set_title(f"Byte ranks at N = {r['n']:,} ({r['n_rank1']} at rank 1, {r['n_rank_le16']} in top 16)", fontsize=11)
for s in ("top", "right"):
    a.spines[s].set_visible(False); b.spines[s].set_visible(False)
fig.tight_layout()
fig.savefig(os.path.join(H, "v12_convergence.png"))
