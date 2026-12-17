# Map (Phase 3)

One self-contained HTML page. No server, no internet, no libraries, so the
demo cannot break on bad Wi-Fi.

Build it from a scored run

    python map/build_map.py out/scored.jsonl --europe map/europe.json \
        --out out/map.html --note "RIS data, week of ..."

What it shows

- One dropdown picks the event, sorted by the highest country value.
- Each country is shaded by its value for that event. No data stays dark.
- A click on a country shows the value, its 95% interval, and the three
  parts (spread, duration, dependency), so the combined number never
  appears without its parts.

Files

- build_map.py   turns scored.jsonl into map.html
- europe.json    country outlines, Natural Earth 50m, clipped to Europe
- make_europe.py rebuilds europe.json (download ne_50m_admin_0_countries.geojson
  from the natural-earth-vector repo first). Gibraltar is below this
  resolution and is not drawn.

## Route layer (nodes and arcs)

The globe can draw the AS path of each event: AS nodes at their registration
country, green arcs for normal hops, red arcs for hops that touch the leaker.

Real data

    python map/export_paths.py out/events.jsonl \
        --countries "data/delegated-*-extended-latest" --out out/paths.json
    python map/build_globe.py out/scored.jsonl --paths out/paths.json ...

Demo data

    python map/gen_demo_paths.py   (invents routes for many_events.jsonl)
