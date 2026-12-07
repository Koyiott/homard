#!/usr/bin/env python3
"""HOMARD V9 rail sampler: the same firmware request `vcgencmd pmic_read_adc DDR_VDD2_A` sends,
issued directly on /dev/vcio (group video, uid 1000) without spawning a process per sample.

Only one mailbox property tag is ever used: GET_GENCMD_RESULT (0x00030080) carrying a read-only
gencmd string (`pmic_read_adc <channel>` or `measure_temp`).  No other tag exists in this file.

    from vcio9 import Rail
    r = Rail(); mA = r.vdd2(); t = r.temp()
Self-test / characterisation:  python3 vcio9.py --n 2000
"""
from __future__ import annotations

import fcntl
import os
import struct
import subprocess
import time

IOCTL_MBOX_PROPERTY = 0xC0086400          # _IOWR(100, 0, char *) on a 64-bit kernel
GET_GENCMD_RESULT = 0x00030080
MAX_STRING = 1024
_ALLOWED = ("pmic_read_adc ", "measure_temp")


class Rail:
    def __init__(self, dev: str = "/dev/vcio") -> None:
        self.fd = os.open(dev, os.O_RDONLY)
        self.words = (MAX_STRING >> 2) + 7

    def gencmd(self, cmd: str) -> str:
        if not cmd.startswith(_ALLOWED):
            raise ValueError("only pmic_read_adc / measure_temp are allowed here")
        raw = cmd.encode() + b"\0"
        buf = bytearray(self.words * 4)
        struct.pack_into("<6I", buf, 0, self.words * 4, 0, GET_GENCMD_RESULT, MAX_STRING, 0, 0)
        buf[24:24 + len(raw)] = raw
        fcntl.ioctl(self.fd, IOCTL_MBOX_PROPERTY, buf, True)
        if struct.unpack_from("<I", buf, 4)[0] != 0x80000000:
            raise RuntimeError("mailbox request failed")
        s = bytes(buf[24:24 + MAX_STRING])
        return s.split(b"\0", 1)[0].decode()

    def adc(self, channel: str = "DDR_VDD2_A") -> float:
        """Current in mA (or volts*1000 for *_V channels)."""
        out = self.gencmd("pmic_read_adc " + channel)
        return float(out.split("=", 1)[1].strip().rstrip("AV")) * 1000.0

    def vdd2(self) -> float:
        return self.adc("DDR_VDD2_A")

    def temp(self) -> float:
        out = self.gencmd("measure_temp")
        return float(out.split("=", 1)[1].split("'")[0])


def vcgencmd_vdd2() -> float:
    out = subprocess.run(["vcgencmd", "pmic_read_adc", "DDR_VDD2_A"], check=True,
                         capture_output=True, text=True).stdout
    return float(out.split("=", 1)[1].strip().rstrip("A")) * 1000.0


def _acf(x, k):
    n = len(x)
    m = sum(x) / n
    v = sum((a - m) ** 2 for a in x)
    return sum((x[i] - m) * (x[i + k] - m) for i in range(n - k)) / v if v else 0.0


def main() -> None:
    import argparse
    import statistics as st
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--compare", type=int, default=200, help="vcgencmd subprocess samples for comparison")
    args = ap.parse_args()
    r = Rail()
    print("raw reply:", repr(r.gencmd("pmic_read_adc DDR_VDD2_A")), "| temp", r.temp())
    t0 = time.monotonic()
    ts, v = [], []
    for _ in range(args.n):
        v.append(r.vdd2())
        ts.append(time.monotonic())
    dt = (ts[-1] - t0) / args.n
    dts = [ts[i + 1] - ts[i] for i in range(len(ts) - 1)]
    print(f"vcio direct : {dt*1e3:.3f} ms/sample ({1/dt:.0f} Hz), per-call min {min(dts)*1e3:.3f} "
          f"median {st.median(dts)*1e3:.3f} p99 {sorted(dts)[int(.99*len(dts))]*1e3:.3f} ms")
    print(f"  mean {st.fmean(v):.3f} mA sd {st.stdev(v):.3f} distinct {len(set(v))} "
          f"repeat-of-previous {sum(1 for i in range(1, len(v)) if v[i] == v[i-1])/len(v):.3f}")
    print("  acf lag1..8:", " ".join(f"{_acf(v, k):+.3f}" for k in range(1, 9)))
    lv = sorted(set(v))
    print("  level steps (mA):", " ".join(f"{b-a:.4f}" for a, b in zip(lv, lv[1:]))[:300])
    if args.compare:
        t0 = time.monotonic()
        w = [vcgencmd_vdd2() for _ in range(args.compare)]
        dt2 = (time.monotonic() - t0) / args.compare
        print(f"vcgencmd    : {dt2*1e3:.3f} ms/sample ({1/dt2:.0f} Hz) mean {st.fmean(w):.3f} sd {st.stdev(w):.3f}")
        print("  acf lag1..4:", " ".join(f"{_acf(w, k):+.3f}" for k in range(1, 5)))


if __name__ == "__main__":
    main()
