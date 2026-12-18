# LeakRadar map (2D Porcelain + 3D Minimalist Relief)

A static web app that shows the pipeline's real route leak events on a 2D map and a 3D globe. Both views share the same data, selection, filters and animation state.

## Run it

From the repository root:

```
python3 map/app/build_data.py \
  --events data/live/events_20261217.jsonl \
  --scored out/scored_real.jsonl --cutoff out/cutoff_real.json \
  --rels data/20261201.as-rel2.txt.bz2 --org data/20261201.as-org2info.jsonl.gz \
  --countries "data/delegated-*-extended-latest" --hegemony data/hegemony.csv \
  --geo map/app/data/ne/ne_50m_admin_0_countries.geojson \
  --places map/app/data/ne/ne_10m_populated_places_simple.geojson \
  --out map/app/data          # only needed after new pipeline output
python3 -m http.server 8765 --directory map/app
```

Open http://localhost:8765 in Chrome or Safari. Add `?demo=1` for the labelled simulation route, and `?mode=3d` to open on the globe.

For live data, run `scripts/live_map.sh` instead: it serves this same app with the collector's newest snapshot (see `map/LIVE.md`).

## Data

- Events, leaker, leak types and scores come from the pipeline output (`events_*.jsonl`, `scored_real.jsonl`). `build_data.py` only reorders paths for display and reruns `leakradar.detect.valley_free` to locate the suspect edge.
- AS locations are the RIR country of registration (approximate, country level). The live map can place networks at their PeeringDB home city instead (`map/place.py`).
- Arcs are schematic adjacencies, not traffic paths. Replay timing is illustrative; observed UTC times are shown separately.
- Served as static files like this, there is no live backend: the Live button stays disabled and the badge says "Archive". `scripts/live_map.sh` enables Live.

## Tests

```
python3 -m pytest -q tests
node --test tests/js/map.test.mjs tests/js/flow.test.mjs
```

## Libraries

MapLibre GL JS 5.24.2 (BSD-3-Clause), Three.js 0.170.0 (MIT), Natural Earth (public domain). Licences are in `vendor/`.
