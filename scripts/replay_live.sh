#!/usr/bin/env bash
# Play a saved recording into the live map, with no network (for demos).
#   bash scripts/replay_live.sh                                    newest recording, real time
#   bash scripts/replay_live.sh data/live/raw_20261217.jsonl 10    that file, 10 times faster
# Then, in another window:  bash scripts/live_map.sh
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python; [[ -x $PY ]] || PY=python3
FILE="${1:-$(ls -t data/live/raw_*.jsonl data/live/raw_*.jsonl.gz 2>/dev/null | head -1)}"
SPEED="${2:-1}"
[[ -n "$FILE" && -f "$FILE" ]] || { echo "No recording found in data/live/"; exit 1; }
RELS=$(ls -t data/*.as-rel2.txt.bz2 2>/dev/null | head -1)
ORG=$(ls -t data/*.as-org2info.jsonl.gz data/*.as-org2info.txt.gz 2>/dev/null | head -1)
echo "replaying $FILE at ${SPEED}x into data/live/snapshot_replay.json (Ctrl-C to stop)"
exec "$PY" -m leakradar.cli replay "$FILE" --speed "$SPEED" --rels "$RELS" ${ORG:+--org "$ORG"} \
  --countries data/delegated-*-extended-latest --snapshot data/live/snapshot_replay.json --quiet
