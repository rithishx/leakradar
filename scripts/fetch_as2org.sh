#!/usr/bin/env bash
# CAIDA AS-to-Organisation mapping (sibling networks), newest file, into ./data
# Pass it to replay/live/archive with --org so two networks of one company are not flagged as a leak.
set -euo pipefail
cd "$(dirname "$0")/.." && mkdir -p data && cd data
BASE=https://publicdata.caida.org/datasets/as-organizations
f=$(curl -fsSL "$BASE/" | grep -oE '[0-9]{8}\.as-org2info\.jsonl\.gz' | sort -u | tail -1 || true)
[[ -n "${f:-}" ]] || f=$(curl -fsSL "$BASE/" | grep -oE '[0-9]{8}\.as-org2info\.txt\.gz' | sort -u | tail -1 || true)
[[ -n "${f:-}" ]] || { echo "Could not list $BASE/ ; download the newest *.as-org2info.jsonl.gz by hand into data/"; exit 1; }
if [[ -s "$f" ]]; then echo "AS2Org: $f (already here)"; else curl -fsSLO "$BASE/$f" && echo "AS2Org: $f"; fi
