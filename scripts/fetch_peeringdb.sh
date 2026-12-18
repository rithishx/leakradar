#!/usr/bin/env bash
# PeeringDB facilities and network presence, for placing each AS at its home city on the live map.
# Display only: leak detection and scores do not use it.
#
# Tries the PeeringDB API first (5 requests, anonymous; rate limited, so it waits between them),
# then CAIDA's daily PeeringDB snapshot (one JSON file with every table) if the API refuses.
# Result: data/peeringdb/{fac,netfac,ix,ixfac,netixlan}.json or data/peeringdb/peeringdb_2_dump_*.json
set -euo pipefail
cd "$(dirname "$0")/.." && mkdir -p data/peeringdb && cd data/peeringdb
UA="leakradar/0.2 (EPITA student project; route-leak research)"

api_ok=1
for obj in fac netfac ix ixfac netixlan; do
  if [[ -s "$obj.json" && -z "${FORCE:-}" ]]; then echo "PeeringDB $obj: already here"; continue; fi
  echo "PeeringDB $obj ..."
  if curl -fsS --retry 2 --retry-delay 30 -A "$UA" "https://www.peeringdb.com/api/$obj?depth=0" -o "$obj.json.tmp" \
     && python3 -c "import json,sys; d=json.load(open('$obj.json.tmp')); sys.exit(0 if d.get('data') else 1)"; then
    mv "$obj.json.tmp" "$obj.json"; echo "  $(python3 -c "import json; print(len(json.load(open('$obj.json'))['data']))") records"
  else
    rm -f "$obj.json.tmp"; api_ok=0; echo "  PeeringDB API refused or failed for $obj"; break
  fi
  sleep 5
done

if [[ $api_ok == 1 ]]; then
  echo "PeeringDB API, $(date -u +%Y-%m-%dT%H:%MZ)" > source.txt
  echo "done: data/peeringdb/ (PeeringDB API)"; exit 0
fi

echo "Trying CAIDA's daily PeeringDB snapshot instead ..."
BASE=https://publicdata.caida.org/datasets/peeringdb
for back in 0 1; do
  ym=$(python3 -c "import datetime as d; t=d.date.today().replace(day=1); t=(t-d.timedelta(days=1)).replace(day=1) if $back else t; print(t.strftime('%Y/%m'))")
  f=$(curl -fsSL "$BASE/$ym/" | grep -oE 'peeringdb_2_dump_[0-9_]+\.json' | sort -u | tail -1 || true)
  if [[ -n "${f:-}" ]]; then
    if [[ -s "$f" ]]; then echo "CAIDA snapshot $f (already here)"; else curl -fsSLO "$BASE/$ym/$f" && echo "CAIDA snapshot $f"; fi
    echo "CAIDA PeeringDB snapshot $f" > source.txt; echo "done: data/peeringdb/$f"; exit 0
  fi
done
echo "Could not get PeeringDB data. Download the newest peeringdb_2_dump_*.json from $BASE/ into data/peeringdb/ by hand."
exit 1
