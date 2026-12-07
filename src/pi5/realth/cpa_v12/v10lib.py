#!/usr/bin/env python3
"""HOMARD V10 shared driver pieces: worker handle, timestamped rail sampling, helper presets, Williams orders."""
from __future__ import annotations

import json
import random
import statistics
import subprocess
import time
from typing import Any

from vcio10 import Rail

PMU_KEYS = ("cycles", "ll_cache_miss_rd", "l3d_cache_allocate", "l2d_cache_refill", "l2d_cache_wb",
            "bus_access", "l1d_cache_refill")
RAW = time.CLOCK_MONOTONIC_RAW          # the worker's clock (t0_ns of `start`)


class Worker:
    def __init__(self, cmd: list[str]) -> None:
        self.cmd_line = cmd
        self.p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.info = self.cmd("info")

    def cmd(self, line: str) -> dict[str, Any]:
        assert self.p.stdin and self.p.stdout
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        r = self.p.stdout.readline()
        if not r:
            raise RuntimeError(f"worker exited during {line[:60]!r}")
        rec = json.loads(r)
        if rec.get("ok") is not True:
            raise RuntimeError(f"worker rejected {line[:60]!r}: {r.strip()}")
        return rec

    def close(self) -> None:
        try:
            assert self.p.stdin
            self.p.stdin.write("quit\n")
            self.p.stdin.flush()
            self.p.wait(timeout=30)
        except Exception:  # noqa: BLE001
            self.p.kill()


_rail: Rail | None = None


def rail() -> Rail:
    global _rail
    if _rail is None:
        _rail = Rail()
    return _rail


def sample_raw(duration: float, t0_ns: int, channel: str | None = None) -> tuple[list[float], list[float], list[float]]:
    """Back-to-back DDR_VDD2_A reads for `duration` s.  Returns (start, end, mA) per read, times in seconds
    on the worker's clock relative to its block start t0_ns.  `channel`: every second read goes to that
    PMIC channel instead (reference-channel probe); those reads are returned with a negative start time."""
    r = rail()
    clk = time.clock_gettime_ns
    ta: list[float] = []
    tb: list[float] = []
    v: list[float] = []
    end = time.monotonic() + duration
    k = 0
    while time.monotonic() < end:
        a = clk(RAW)
        if channel and k % 2:
            x = r.adc(channel)
            b = clk(RAW)
            ta.append(-(a - t0_ns) * 1e-9)
        else:
            x = r.vdd2()
            b = clk(RAW)
            ta.append((a - t0_ns) * 1e-9)
        tb.append((b - t0_ns) * 1e-9)
        v.append(x)
        k += 1
    return ta, tb, v


def mean_sd(v: list[float]) -> tuple[float, float]:
    return statistics.fmean(v), (statistics.stdev(v) if len(v) > 1 else 0.0)


def read_temp() -> float:
    return rail().temp()


def balanced(rng: random.Random, nbytes: int) -> bytes:
    n = 8 * nbytes
    ones = set(rng.sample(range(n), n // 2))
    b = bytearray(nbytes)
    for i in ones:
        b[i // 8] |= 0x80 >> (i % 8)
    return bytes(b)


def williams(n: int) -> list[list[int]]:
    """Williams design: sequences of n treatments balanced for first-order carry-over."""
    first = [0]
    lo, hi = 1, n - 1
    while len(first) < n:
        first.append(lo); lo += 1
        if len(first) < n:
            first.append(hi); hi -= 1
    rows = [[(x + k) % n for x in first] for k in range(n)]
    if n % 2:
        rows += [list(reversed(r)) for r in rows]
    return rows


HELPERS = {
    "none": "mode=none",
    "spin": "mode=spin",
    "stream_r": f"mode=stream size={8 << 20} stride=64 lines=1 wr=0",
    "flush_ab": "mode=flush fsel=3 fop=0",
    "flush_trail": "mode=flush fsel=3 fop=0 lag=4",
}


def helper_spec(name: str) -> str:
    return HELPERS.get(name, name)
