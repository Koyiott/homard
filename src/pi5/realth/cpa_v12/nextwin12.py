#!/usr/bin/env python3
"""Seconds to wait (on the analysis host) until the next cooling window, from a fetch12.sh NOTCOOLING line:
   NOTCOOLING now=<utc> last=<utc> acq sys <plan> <rounds> <session> <seg> ...
A segment lasts runs x 6.27 s + 3 s (measured: 852 s for 136 runs, 151 s for 24); the fetch is aimed 25 s after its end."""
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
line = sys.argv[1]
now = line.split("now=")[1].split()[0]
last = line.split("last=")[1].split()
ts = lambda s: datetime.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
plan, rounds = last[3], int(last[4])
runs = rounds * len(json.load(open(os.path.join(HERE, "plans", plan + ".json")))["conditions"])
end = ts(last[0]) + datetime.timedelta(seconds=runs * 6.27 + 3)
wait = (end - ts(now)).total_seconds() + 25
print(int(wait) if wait > 0 else 45)
