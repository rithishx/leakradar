#!/usr/bin/env bash
# Collect real RIS Live data for as long as it runs (aim: 7+ days), one raw file per UTC day.
# It also keeps data/live/snapshot.json current for the live map (bash scripts/live_map.sh).
# Raw messages go to data/live/raw_YYYYMMDD.jsonl.gz (gzip, about 5 GB a day; appended, so restarting never loses data);
# each run's events go to data/live/events_YYYYMMDD_HHMMSS.jsonl (+ .meta.json), so a restart never overwrites. The Mac is kept awake while it runs.
#   bash scripts/collect_live.sh            # until you press Ctrl-C
#   bash scripts/collect_live.sh 10         # a 10-minute test run
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python; [[ -x $PY ]] || PY=python3
RELS=$(ls -t data/*.as-rel2.txt.bz2 2>/dev/null | head -1)
ORG=$(ls -t data/*.as-org2info.jsonl.gz data/*.as-org2info.txt.gz 2>/dev/null | head -1)
[[ -n "$RELS" ]] || { echo "Run scripts/fetch_reference.sh first (no CAIDA file in data/)"; exit 1; }
ls data/delegated-*-extended-latest >/dev/null 2>&1 || { echo "Run scripts/fetch_reference.sh first (no RIR files)"; exit 1; }
AWAKE=""; command -v caffeinate >/dev/null && AWAKE="caffeinate -i"
mkdir -p data/live
TEST_MIN="${1:-}"
echo "CAIDA: $RELS   AS2Org: ${ORG:-none}   collectors: rrc00,rrc03,rrc12,rrc21"
while true; do
  day=$(date -u +%Y%m%d)
  if [[ -n "$TEST_MIN" ]]; then mins=$TEST_MIN; else mins=$(( (86400 - $(date -u +%s) % 86400) / 60 + 1 )); fi
  echo "[$(date -u +%H:%MZ)] collecting into data/live/raw_$day.jsonl.gz for $mins min"
  $AWAKE "$PY" -m leakradar.cli live --rels "$RELS" --countries data/delegated-*-extended-latest \
      ${ORG:+--org "$ORG"} --collectors rrc00,rrc03,rrc12,rrc21 \
      --save "data/live/raw_$day.jsonl.gz" --out "data/live/events_${day}_$(date -u +%H%M%S).jsonl" --minutes "$mins" \
      --snapshot data/live/snapshot.json \
      || { echo "live mode stopped (network?); retrying in 30 s"; sleep 30; }
  [[ -n "$TEST_MIN" ]] && break
done
