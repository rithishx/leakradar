#!/usr/bin/env bash
# Download the reference data the prototype needs into ./data
#   1. CAIDA AS relationships (serial-2, monthly)  -> who is customer / provider / peer
#   2. RIR delegated-extended files (all five RIRs) -> which country each ASN is registered in
#
# Usage:  bash scripts/fetch_reference.sh            (tries the last few months for CAIDA)
#         bash scripts/fetch_reference.sh 201906     (a specific month, e.g. for the 2019 replay)
set -euo pipefail
mkdir -p data && cd data

CAIDA=https://publicdata.caida.org/datasets/as-relationships/serial-2
get_caida() { curl -fsSLO "$CAIDA/$1.as-rel2.txt.bz2" && echo "CAIDA: $1.as-rel2.txt.bz2"; }

if [[ $# -ge 1 ]]; then
  get_caida "${1}01"
else
  ok=0
  for back in 0 1 2 3; do
    m=$(python3 -c "import datetime as d; t=d.date.today(); y,mo=divmod(t.year*12+t.month-1-$back,12); print(f'{y}{mo+1:02d}')")
    if get_caida "${m}01"; then ok=1; break; fi
  done
  [[ $ok == 1 ]] || { echo "No recent CAIDA file found; pick one by hand from $CAIDA/"; exit 1; }
fi

for url in \
  https://ftp.ripe.net/pub/stats/ripencc/delegated-ripencc-extended-latest \
  https://ftp.arin.net/pub/stats/arin/delegated-arin-extended-latest \
  https://ftp.apnic.net/stats/apnic/delegated-apnic-extended-latest \
  https://ftp.lacnic.net/pub/stats/lacnic/delegated-lacnic-extended-latest \
  https://ftp.afrinic.net/pub/stats/afrinic/delegated-afrinic-extended-latest; do
  curl -fsSLO "$url" && echo "RIR: $(basename "$url")" || echo "FAILED: $url (find it on that RIR's statistics page)"
done
ls -lh
