#!/usr/bin/env bash
# Test the method on documented past leaks, from RIPE's archive. Several GB of downloads; resumable.
#   bash scripts/past_leaks.sh                         the three main leaks
#   bash scripts/past_leaks.sh cloudflare-2026-01      only this one (ids in eval/incidents.json)
# Result: out/past/report.md
# Reference data goes to data/past, NOT data/: the other scripts take the newest file they find in data/.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python; [[ -x $PY ]] || PY=python3
"$PY" -c "import numpy, scipy" 2>/dev/null || "$PY" -m pip install -q -r requirements.txt
ONLY=(); [[ $# -ge 1 ]] && ONLY=(--only "$(IFS=,; echo "$*")")
AWAKE=""; command -v caffeinate >/dev/null && AWAKE="caffeinate -i"
REFS=data/past; mkdir -p "$REFS" out/past
exec > >(tee -a out/past/run.log) 2>&1
echo "=== $(date -u '+%Y-%m-%d %H:%M:%S') UTC  $*"
LIST=$("$PY" -m leakradar.pastleaks list ${ONLY[@]+"${ONLY[@]}"})

# get FOLDER FILE: from CAIDA's public server, else from its older address; fails if neither has it
get() {
  local base
  if [[ -s "$REFS/$2" ]]; then echo "  $2 (already here)"; return 0; fi
  for base in https://publicdata.caida.org/datasets https://data.caida.org/datasets; do
    for _ in 1 2 3; do                                          # CAIDA's server sometimes resets the connection
      if curl -fsSL "$base/$1/$2" -o "$REFS/$2.part" && [[ -s "$REFS/$2.part" ]]; then
        mv "$REFS/$2.part" "$REFS/$2"; echo "  $2"; return 0
      fi
      sleep 5
    done
    echo "    not from $base/$1/$2"
  done
  return 1
}

echo "1/4 reference data of the time"
orgs=""
for _ in 1 2 3 4; do
  orgs=$(curl -fsSL https://publicdata.caida.org/datasets/as-organizations/ | grep -oE '[0-9]{8}\.as-org2info\.(jsonl|txt)\.gz' | sort -u || true)
  [[ -n "$orgs" ]] && break
  sleep 5
done
echo "  organisation files listed by CAIDA: $(grep -c . <<<"$orgs" || true)"
while read -r id month day before; do
  get as-relationships/serial-2 "${month}01.as-rel2.txt.bz2" || {
    echo "STOP: no relationship file for $id. Send Claude the lines above."; exit 1; }
  d=$(awk -v m="${day//-/}" 'substr($0,1,8) <= m {d = substr($0,1,8)} END {print d}' <<<"$orgs")
  found=0
  for f in $(grep "^${d:-none}" <<<"$orgs" || true); do           # jsonl sorts before txt
    if get as-organizations "$f"; then found=1; break; fi
  done
  [[ $found == 1 ]] || echo "  no organisation file for $day (sibling networks may be flagged)"
  h="$REFS/hegemony_$before.csv"                                # the day before, so the leak itself is not in it
  if [[ -s "$h" ]]; then echo "  hegemony $before"; else
    "$PY" scripts/fetch_hegemony.py --date "$before" --out "$h" || echo "  no hegemony for $before: that leak will not be scored"
  fi
done <<<"$LIST"

echo "2/4 archive files from RIPE"
$AWAKE "$PY" -m leakradar.pastleaks fetch ${ONLY[@]+"${ONLY[@]}"}
echo "3/4 archive against our own recording"
if [[ -s data/live/raw_20261226.jsonl.gz ]]; then
  "$PY" -m leakradar.pastleaks check-live | tee out/past/check_live.txt || echo "  comparison failed; the test goes on"
fi
echo "4/4 replay and comparison"
$AWAKE nice -n 10 "$PY" -m leakradar.pastleaks run ${ONLY[@]+"${ONLY[@]}"} --workers "${WORKERS:-4}"
