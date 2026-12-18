# Live map

Shows what the collection is detecting now, on the map app in map/app (unchanged).

    Terminal 1:  bash scripts/collect_live.sh      # real time; or: bash scripts/replay_live.sh  (offline)
    Terminal 2:  bash scripts/live_map.sh          # opens http://localhost:8765

The page updates by itself: the app checks /data/live.json every 5 s and merges new events in
place (incident list, country colours, open detail panel), keeping the current selection and
replay. The status pill shows "Live · updated N s ago"; History pauses the updates, Live resumes.

It opens on an overview of every current leak, drawn over the live announcements:

- Cyan (background): the busiest announcement links touching Europe, counted by the collector
  from every RIS Live announcement (1 per message per AS link, fading with a 5-minute half-life).
  Brighter and wider = more updates. The collector puts the top 4,000 in the snapshot; the server
  sends the 1,500 busiest that the map can place (`--max-links`). Layers > Live announcements
  turns it off. It is display only: it does not feed detection or scoring.
- Red (foreground): each suspected leak as its suspect hop (the AS that leaked → the neighbour it
  leaked to), thicker and brighter for a higher score, with a ring (2D) or larger dot (3D) when it
  started in the last 2 minutes. The "Sustained only" and country filters apply.

Both layers move: cyan pulses travel along the announcement links in the direction announcements
crossed them (origin → observer; the collector records each link's direction share), busier links
pulsing more often; red pulses stream along each leak from the leaker to its neighbour, faster for
higher scores. Long links take longer to cross. Pulses stop while a route is open, and with the
system's reduced-motion setting.

Click a red leak on the 2D map, or pick one from Incidents, to see its full route (the cyan layer
dims); close the detail panel (✕) to go back to the overview. The 3D globe opens straight on and
centred on Europe so long routes stay in view; pick leaks there from the Incidents list.

The collector only counts announcements when it writes a snapshot (`--snapshot`); turn it off with
`--activity-top 0`, change the fade with `--activity-half-life`.
The faint background network is drawn once at load, so its new links appear after a reload.
Opened without the live server (plain http.server), the app behaves as before ("Archive").

## How it works

1. `leakradar.cli live|replay --snapshot FILE` writes the event builder's current state every
   5 s: every open event, plus events that closed in the last 30 min (`--snapshot-every`,
   `--snapshot-window`). The file is replaced atomically, so a reader never sees half of it.
2. `map/live_server.py` loads the reference data once (CAIDA relationships and AS2Org, RIR
   countries, IHR hegemony, ASPA), scores the snapshot and turns it into the same bundle as
   `map/app/build_data.py`, using that script's own helpers. It serves the app, with
   `/data/bundle.json` (and `/data/live.json`) built from the newest `data/live/snapshot*.json`,
   and `/data/status.json` with the snapshot's age and counts.
3. `replay --speed N` plays a recording at N times real time, so a saved session drives the
   map exactly like live data.

## Differences from an archive bundle (build_data.py)

- No 95% interval on live scores (the bootstrap is too slow to rerun every few seconds).
  Open events are scored on their duration so far, so a sustained leak's score rises.
- AS positions are computed once for every registered AS, so nodes stay put between refreshes.
- At most 300 events are sent (`--max-events`): the newest first, then the highest scores.
- Each event has an `aspa` verdict (confirmed / cannot_tell / contradicted) when ASPA records
  are loaded. The app does not display it yet.
- The cut-off is provisional (120 s) until fitted on days of data (`CUTOFF=... live_map.sh`).

On the 10-minute recording of 17 Dec, the live bundle matches build_data.py's for all 832
events (same scores, same paths); tests/test_live.py checks this on the demo data.

## Where networks are drawn

With PeeringDB data (`scripts/fetch_peeringdb.sh`, picked up by `scripts/live_map.sh`), each network
sits at its home city: the city in its registration country where PeeringDB lists most of its data
centres and exchange points (map/place.py). Networks sharing a city are spread on a small spiral
around it. Networks with no PeeringDB presence in their registration country stay at the country
position and are drawn hollow on the 2D map. Big multinational networks are one point (their home
city), so many lines meet there. Positions are for display only; scores and country impact do not
use them. On the 17 Dec data: 19,116 networks get a home city; 1,504 of the 2,815 networks on the
live map.
