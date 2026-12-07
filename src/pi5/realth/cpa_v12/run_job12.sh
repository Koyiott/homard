#!/bin/bash
# HOMARD V12 campaign job (uid 1000, strictly sequential, one step at a time): ./run_job12.sh <tag> <jobfile>
#   acq sys <plan> <rounds> <session> <seg> <keylabel|@TARGET> <pause C> <resume C>
#   mark <NAME>        touch $RUN/<NAME>
#   idle <seconds>
# Same measurement step as run_job11b.sh (cool to < 50 C, then acq11.py unchanged, driver on CPU 0), plus:
#   - @TARGET -> "V12-target-<nonce>": 16 bytes of /dev/urandom drawn once per run and kept in
#     $RUN/target_label.sealed (mode 0600); the label is never written to progress or logs.
#     worker seed = sha256("HOMARD-V12-KEY|<label>"), driver seed = sha256("HOMARD-V12-IN|tag|session|seg|plan")
#   - reduce12.py after every segment (-> <csv>.obs.csv, no key material)
#   - segments.tsv (one line per segment: times, exit code, throttle flags, end temperature)
#   - COOLING / FETCHING files: data are read from the board only between segments (fetch12.sh)
#   - a STOP file ends the job at the next segment boundary; 5 consecutive failed segments end the job
set -u
D=$HOME/homard-v12
B=$HOME/homard-v10            # unchanged V10 worker binary
cd "$D" || exit 1
TAG=$1; JOB=$2
RUN=results/$TAG-$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$RUN"
echo "$RUN" > "results/LAST_$TAG"
sha256sum "$B/cpaveh10_sys" "$B/cpaveh10.c" acq11.py v10lib.py vcio10.py reduce12.py run_job12.sh "$JOB" plans/*.json > "$RUN/harness.sha256"
cp "$JOB" "$RUN/job.txt"
( umask 077; printf 'V12-target-%s\n' "$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')" > "$RUN/target_label.sealed" )
hseed() { echo "0x$(printf '%s' "$1" | sha256sum | cut -c1-15)"; }
temp() { vcgencmd measure_temp | sed -E "s/temp=([0-9.]+).*/\1/"; }
cool() {
  touch "$RUN/COOLING"
  for i in $(seq 1 120); do awk -v t="$(temp)" 'BEGIN{exit !(t < 50.0)}' && break; sleep 10; done
  rm -f "$RUN/COOLING"; sleep 2
  for i in $(seq 1 60); do [ -e "$RUN/FETCHING" ] || break; sleep 2; done
  rm -f "$RUN/FETCHING"
}
envsnap() {
  { echo "utc $(date -u +%FT%TZ)"; echo "uptime $(uptime)"; echo "throttled $(vcgencmd get_throttled)"; echo "temp $(vcgencmd measure_temp)"
    echo "clock_arm $(vcgencmd measure_clock arm)"; echo "governor $(cat /sys/devices/system/cpu/cpu2/cpufreq/scaling_governor)"
    echo "kernel $(uname -a)"; echo "id $(id)"; echo "openssl $(openssl version)"; echo "loadavg $(cat /proc/loadavg)"; free -m
    ps -eo pid,user,pcpu,pmem,etime,comm --sort=-pcpu | head -12; who; } > "$1" 2>&1
}
P="$RUN/progress.txt"; SEGS="$RUN/segments.tsv"
echo "start $(date -u +%FT%TZ)" > "$P"
printf 'idx\tkind\tplan\trounds\tsession\tseg\tkeytoken\tpause\tresume\tstart_utc\tend_utc\trc\tthrottled\ttemp_end\n' > "$SEGS"
envsnap "$RUN/env_start.txt"
idx=0; fails=0
while read -r kind bin plan rounds sess seg wl tp tr; do
  [ -z "${kind:-}" ] && continue
  case "$kind" in \#*) continue;; esac
  if [ -e "$RUN/STOP" ]; then echo "$(date -u +%FT%TZ) STOP file found, ending job" >> "$P"; break; fi
  if [ "$kind" = "idle" ]; then echo "$(date -u +%FT%TZ) idle $bin s" >> "$P"; sleep "$bin"; continue; fi
  if [ "$kind" = "mark" ]; then touch "$RUN/$bin"; echo "$(date -u +%FT%TZ) mark $bin" >> "$P"; continue; fi
  idx=$((idx + 1))
  cool
  PT=${tp:-75}; RT=${tr:-71}
  label=$wl; [ "$wl" = "@TARGET" ] && label=$(cat "$RUN/target_label.sealed")
  t_start=$(date -u +%FT%TZ)
  echo "$t_start $kind $bin $plan $rounds $sess $seg $wl pause $PT resume $RT" >> "$P"
  S="$RUN/$sess"; mkdir -p "$S"; cp "plans/$plan.json" "$S/" 2>/dev/null
  envsnap "$S/env_${plan}_${seg}.txt"
  taskset -c 0 python3 -B acq11.py --binary "$B/cpaveh10_$bin" --plan "plans/$plan.json" --session "$sess" --seg "$seg" \
     --rounds "$rounds" --seed "$(hseed "HOMARD-V12-KEY|$label")" --gseed "$(hseed "HOMARD-V12-IN|$TAG|$sess|$seg|$plan")" \
     --pause-temp "$PT" --resume-temp "$RT" --out "$S/${plan}_${seg}.csv" >> "$S/acq.log" 2>&1 < /dev/null
  rc=$?
  thr=$(vcgencmd get_throttled | cut -d= -f2); te=$(temp)
  if [ $rc -ne 0 ]; then echo "$(date -u +%FT%TZ) FAILED acq $plan $sess $seg rc=$rc" >> "$P"; fails=$((fails + 1)); else fails=0; fi
  taskset -c 0 python3 -B reduce12.py "$S/${plan}_${seg}.csv" >> "$S/reduce.log" 2>&1 < /dev/null \
     || echo "$(date -u +%FT%TZ) FAILED reduce $plan $sess $seg" >> "$P"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$idx" "$kind" "$plan" "$rounds" "$sess" "$seg" "$wl" "$PT" "$RT" \
     "$t_start" "$(date -u +%FT%TZ)" "$rc" "$thr" "$te" >> "$SEGS"
  if [ $fails -ge 5 ]; then echo "$(date -u +%FT%TZ) 5 consecutive failed segments, ending job" >> "$P"; touch "$RUN/ABORTED"; break; fi
done < "$JOB"
envsnap "$RUN/env_end.txt"
echo "done $(date -u +%FT%TZ)" >> "$P"
touch "$RUN/DONE"
