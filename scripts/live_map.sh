#!/usr/bin/env bash
# Open the map with live data at http://localhost:8765 (reload the page to see the newest state).
# Feed it from another Terminal window with one of:
#   bash scripts/collect_live.sh        real time from RIPE RIS Live (needs internet)
#   bash scripts/replay_live.sh         a saved recording, offline (for demos)
# The brief/sustained cut-off is provisional (120 s) until it is fitted on days of data:
#   CUTOFF=out/cutoff.json bash scripts/live_map.sh
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python; [[ -x $PY ]] || PY=python3
if ! "$PY" -c "import numpy" 2>/dev/null; then
  echo "Installing the Python packages in requirements.txt (numpy and scipy are new)..."
  "$PY" -m pip install -q -r requirements.txt || { echo "pip install failed: run  $PY -m pip install -r requirements.txt"; exit 1; }
fi
RELS=$(ls -t data/*.as-rel2.txt.bz2 2>/dev/null | head -1)
ORG=$(ls -t data/*.as-org2info.jsonl.gz data/*.as-org2info.txt.gz 2>/dev/null | head -1)
[[ -n "$RELS" && -f data/hegemony.csv ]] || { echo "Reference data missing: run scripts/today.command first"; exit 1; }
ASPA=""; [[ -f data/rpki/json ]] && ASPA=data/rpki/json
# AS home cities from PeeringDB (scripts/fetch_peeringdb.sh); without it ASes sit at their country
PDB=""; { [[ -s data/peeringdb/fac.json ]] || compgen -G "data/peeringdb/peeringdb_2_dump_*.json" >/dev/null; } && PDB=data/peeringdb
PORT="${PORT:-8765}"
( sleep 6; command -v open >/dev/null && open "http://localhost:$PORT" ) &
exec "$PY" map/live_server.py --snapshot "data/live/snapshot*.json" --rels "$RELS" ${ORG:+--org "$ORG"} \
  --countries data/delegated-*-extended-latest --hegemony data/hegemony.csv ${ASPA:+--aspa "$ASPA"} ${PDB:+--peeringdb "$PDB"} \
  --cutoff "${CUTOFF:-120}" --port "$PORT"
