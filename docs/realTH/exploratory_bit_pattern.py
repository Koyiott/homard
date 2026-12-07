#!/usr/bin/env python3
"""EXPLORATORY (not preregistered): is the per-bit leak pattern of the V12 campaign a property of the key or of
the bit position?  Reads evidence/final/EST.json and one key file.  Per-bit slope = c_b * (1 - 2 V_b) / N."""
import glob, json, os
import numpy as np

H = os.path.dirname(os.path.abspath(__file__))
sc = json.load(open(os.path.join(H, "evidence/final/EST.json")))["scopes"]
k = json.load(open(sorted(glob.glob(os.path.join(H, "evidence/camp12/T10/a2s_*key.json")))[0]))
bits = lambda h: np.array([(b >> (7 - i)) & 1 for b in bytes.fromhex(h) for i in range(8)])
V = {"S": bits(k["V_S"]), "P": bits(k["V_P"])}
slope = lambda name: np.array(sc[name]["c"]) * (1 - 2 * V[name[0]]) / sc[name]["n"] * 1e3     # uA/bit
s1, p1, s2, sa = (slope(n) for n in ("S/stage1", "P/stage1", "S/stage2", "S/all"))
r = lambda a, b: float(np.corrcoef(a, b)[0, 1])
print(f"per-bit slope, same key, disjoint inputs (S stage 1 vs S stage 2): r = {r(s1, s2):+.3f}")
print(f"per-bit slope, different keys, same rounds (S stage 1 vs P stage 1): r = {r(s1, p1):+.3f}")
print(f"per-bit slope, different keys (P stage 1 vs S stage 2):             r = {r(p1, s2):+.3f}")
neg = sa < 0
print(f"bits with a negative slope on K_S at N = {sc['S/all']['n']}: {int(neg.sum())} of 240")
print("  per byte of V:   ", neg.reshape(30, 8).sum(1).tolist())
print("  per bit in byte: ", neg.reshape(30, 8).sum(0).tolist(), "(MSB first)")
