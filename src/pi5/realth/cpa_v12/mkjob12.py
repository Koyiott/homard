#!/usr/bin/env python3
"""HOMARD V12 campaign job file (CPA_V12_PLAN.md §4).  Deterministic; prints the job to stdout.

15 sessions of 15 target segments each, every session opened by a known-key segment (own published key label);
sessions T01-T05 = stage 1 (rings S and P, 68 rounds), T06-T15 = stage 2 (ring S, 136 rounds); closing known-key
segment T16.  Every segment: A2 thermostat 75 / 71 C, cool-down to < 50 C first (run_job12.sh)."""
NSESS, PER, STAGE1 = 15, 15, 5
out = ["# HOMARD V12 campaign: stage 1 = T01..T05 (evalw_gcm35, rings S+P), stage 2 = T06..T15 (a2s_gcm35, ring S)"]
for s in range(1, NSESS + 1):
    sess = f"T{s:02d}"
    out.append(f"acq sys kkw_gcm35 24 {sess} k V12-kk-{sess} 75 71")
    plan, rounds = ("evalw_gcm35", 68) if s <= STAGE1 else ("a2s_gcm35", 136)
    for j in range(1, PER + 1):
        out.append(f"acq sys {plan} {rounds} {sess} a{j:02d} @TARGET 75 71")
    if s == STAGE1:
        out.append("mark STAGE1_DONE")
out.append(f"acq sys kkw_gcm35 24 T{NSESS + 1:02d} k V12-kk-T{NSESS + 1:02d} 75 71")
print("\n".join(out))
