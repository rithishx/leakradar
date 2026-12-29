#!/usr/bin/env bash
# Analyse the recorded period: baseline filter, cut-off, scores, ASPA check, report.
#   bash scripts/analyse_week.sh                                  the thesis period (24-28 Dec 2026, UTC)
#   START="2026-12-24 08:19:40" END="2026-12-26 00:00:00" bash scripts/analyse_week.sh
# Safe to run while collecting: the day still being recorded is skipped. Finished days are
# remembered in out/week/changes, so running it again only reads the new days.
# Result: out/week/run/report.md
set -euo pipefail
cd "$(dirname "$0")/.."
START="${START:-2026-12-24 08:19:40}"; END="${END:-2026-12-28 23:47:13}"
OUT="${OUT:-out/week}"
PY=.venv/bin/python; [[ -x $PY ]] || PY=python3
"$PY" -c "import numpy, scipy" 2>/dev/null || "$PY" -m pip install -q -r requirements.txt
"$PY" -c "import orjson" 2>/dev/null || "$PY" -m pip install -q orjson || echo "(orjson not installed: slower, same result)"
RELS=$(ls -t data/*.as-rel2.txt.bz2 | head -1); ORG=$(ls -t data/*.as-org2info.jsonl.gz | head -1)
ASPA=""; [[ -f data/rpki/json ]] && ASPA=data/rpki/json
AWAKE=""; command -v caffeinate >/dev/null && AWAKE="caffeinate -i"
mkdir -p "$OUT"
echo "1/3 reading the recordings (slow, several minutes per day)"
$AWAKE nice -n 10 "$PY" -m leakradar.week extract --raw data/live/raw_202612{22,23,24,25,26,27,28,29,30,31}.jsonl.gz \
    --rels "$RELS" --org "$ORG" --countries "data/delegated-*-extended-latest" --out "$OUT/changes" --workers "${WORKERS:-2}"
echo "2/3 baseline and incidents, $START to $END UTC"
$AWAKE nice -n 10 "$PY" -m leakradar.week build --changes "$OUT/changes" --out "$OUT/run" --start "$START" --end "$END" --variants all
echo "3/3 cut-off, scores, ASPA, report"
$AWAKE nice -n 10 "$PY" -m leakradar.week analyse --run "$OUT/run" --rels "$RELS" --org "$ORG" --hegemony data/hegemony.csv ${ASPA:+--aspa "$ASPA"}
echo; echo "Done: $OUT/run/report.md"
