#!/usr/bin/env bash
# CS 5 / LeakRadar: fetch today's real data, one step after another. Double-click it or run
#   bash scripts/today.command
# Each step prints OK or FAILED; a failed step does not stop the others. Log: data/today.log
cd "$(dirname "$0")/.." || exit 1
mkdir -p data
exec > >(tee -a data/today.log) 2>&1
echo "== $(date) =="
if [[ ! -x .venv/bin/python ]]; then python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; fi
PY=.venv/bin/python
step() { echo; echo "### $1"; shift; if "$@"; then echo "OK"; else echo "FAILED (see above)"; FAILS="$FAILS\n  - $1"; fi; }
FAILS=""
step "1. CAIDA relationships + RIR country files" bash scripts/fetch_reference.sh
step "5. CAIDA AS-to-Organisation (siblings)"      bash scripts/fetch_as2org.sh
step "6. ASPA records (rpki-client)"               bash scripts/fetch_aspa.sh
step "4. IHR AS Hegemony per European country"     "$PY" scripts/fetch_hegemony.py
step "2. Live mode test: 10 minutes of RIS Live"   bash scripts/collect_live.sh 10
echo; echo "== Summary =="; ls -lh data | grep -v '^total'
[[ -n "$FAILS" ]] && printf "Failed steps:$FAILS\n" || echo "All steps OK."
cat <<'MSG'

Next (item 3, 7+ days of real events): leave this running in its own Terminal window:
    bash scripts/collect_live.sh
It keeps the Mac awake and writes one file per day to data/live/. Ctrl-C stops it; running it
again appends, so nothing is lost.
MSG
