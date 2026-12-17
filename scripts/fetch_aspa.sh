#!/usr/bin/env bash
# Real ASPA records (validated by rpki-client) into data/rpki/json
#   1. If rpki-client is installed, run it here (validates the whole RPKI: 10-30 minutes).
#   2. Otherwise download the JSON published by the rpki-client project itself
#      (console.rpki-client.org runs rpki-client continuously; same format as `rpki-client -j`).
set -euo pipefail
cd "$(dirname "$0")/.." && mkdir -p data/rpki data/rpki-cache
if command -v rpki-client >/dev/null 2>&1 && [[ "${1:-}" != "--download" ]]; then
  echo "Running rpki-client (this validates the whole RPKI and can take 10-30 minutes)..."
  rpki-client -j -d data/rpki-cache data/rpki
  src="rpki-client $(rpki-client -V 2>&1 | head -1) run locally"
else
  echo "rpki-client not installed: downloading its published output (about 100 MB)..."
  curl -fSL --retry 2 -o data/rpki/json.part https://console.rpki-client.org/vrps.json
  mv data/rpki/json.part data/rpki/json
  src="console.rpki-client.org/vrps.json"
fi
python3 - "$src" <<'PY'
import json, sys, datetime
d = json.load(open("data/rpki/json"))
aspas = d.get("aspas", [])
print(f"ASPA records: {len(aspas)}  (ROAs: {len(d.get('roas', []))})  source: {sys.argv[1]}")
json.dump({"source": sys.argv[1], "fetched_utc": datetime.datetime.utcnow().isoformat(timespec="seconds"),
           "aspa_records": len(aspas), "buildtime": d.get("metadata", {}).get("buildtime")},
          open("data/rpki/source.json", "w"), indent=1)
if not aspas:
    print("WARNING: no 'aspas' in the file. Check the rpki-client version (ASPA output needs 8.x+).")
PY
echo "Use it with:  python -m leakradar.cli aspa <events> --aspa data/rpki/json --rels <CAIDA file>"
