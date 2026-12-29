<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/leakradar-logo-dark.png">
    <img src="docs/brand/leakradar-logo-light.png" alt="LeakRadar: measuring the impact of route leaks across Europe" width="560">
  </picture>
</p>

# LeakRadar

*Measuring the impact of BGP route leaks on European networks*. CS 5 Action Learning project, EPITA
(Alero Awani, Om Balu, Rithishkar Gopalakrishnan).

LeakRadar watches BGP announcements from RIPE RIS, flags routes that break the valley-free rule
(suspected route leaks, RFC 7908 types 1-4), groups them into incidents with a start, an end and
a duration, and scores each incident for every European country by **spread x duration x
dependency**. A 2D map and a 3D globe show the suspected leaks live, over the normal routing activity.

Everything LeakRadar reports is a **suspected** leak: a route that looks wrong given CAIDA's
inferred business relationships. See [Known limits](#known-limits).

## Status (18 Dec 2026)

| Part | State |
|---|---|
| Live collection from RIS (rrc00, rrc03, rrc12, rrc21) | Built; collecting since 17 Dec with gaps (logged in `docs/decisions.md`). Target 7+ days |
| Leak detection, incidents, ASPA second opinion | Built, running on live data |
| Severity score per country (with 95% interval) | Built; live scores are provisional (cut-off from 10 min of data) |
| Live map, 2D and 3D | Built (`scripts/live_map.sh`) |
| Baseline filter (drop routes that always look leaked) | Not built yet |
| Cut-off, scores and validation on the full week | After 7+ days of data |
| Comparison with Cloudflare Radar | Phase 4 |

Key dates: thesis and GenAI document 4 Jan; Action Learning week 18-22 Jan.

## Quick start (demo data, no internet)

```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/make_demo_data.py                         # synthetic demo data into samples/
python -m pytest -q                                      # 79 tests should pass
node --test tests/js/map.test.mjs tests/js/flow.test.mjs # 19 map tests (Node 18+)
python -m leakradar.cli replay samples/demo_updates.jsonl \
    --rels samples/rels_demo.txt --countries samples/delegated_demo.txt
```

The demo data is **synthetic** (invented ASNs and prefixes). It contains one 2-hour leak seen by
two observation points and one 2-second artefact seen by one, which is exactly the distinction
the project is about.

## Live map on real data

**1. Reference data (once, needs internet; all of it lands in `data/`, which git ignores):**

```bash
bash scripts/fetch_reference.sh      # CAIDA AS relationships + RIR country files
bash scripts/fetch_as2org.sh         # CAIDA AS-to-organisation (sibling networks)
bash scripts/fetch_aspa.sh           # ASPA records (rpki-client, or its published JSON)
python3 scripts/fetch_hegemony.py    # IHR AS hegemony per European country -> data/hegemony.csv
bash scripts/fetch_peeringdb.sh      # PeeringDB, to draw networks at their home city
```

**2. Collect** (Terminal tab 1, leave it running):

```bash
scripts/collect_live.sh              # until Ctrl-C; `scripts/collect_live.sh 10` = 10-minute test
```

It writes `data/live/raw_YYYYMMDD.jsonl.gz` (all messages, about 5 GB a day), one
`events_*.jsonl` per run, and `data/live/snapshot.json` every 5 s. It keeps the Mac awake, but
**closing the lid or the Terminal tab stops it**: keep the Mac plugged in with the lid open.

**3. Map** (Terminal tab 2):

```bash
scripts/live_map.sh                  # opens http://localhost:8765
```

The map opens on an overview: suspected leaks in rose (thicker = higher score), the busiest
announcement links touching Europe in blue, and moving pulses in the direction announcements travel.
Click a leak, or pick one from Incidents, for its full route and evidence. Details in
[`map/LIVE.md`](map/LIVE.md).

**Other ways to run it:**

- Replay a recording for a demo, without internet (not while collecting):
  `scripts/replay_live.sh data/live/raw_20261217.jsonl.gz 10` (10x speed), then `scripts/live_map.sh`.
- The archived map of a fixed run: `python3 -m http.server 8000 --directory map/app`, then open
  http://localhost:8000 (add `?mode=3d` for the globe). See [`map/app/README.md`](map/app/README.md).

## How a leak is flagged and scored

1. **Flag.** Each AS path is checked against CAIDA relationships (customer-provider or peer). A
   route may go up, across one peer link, then down. A network that passes a route learned from
   a provider or peer on to another provider or peer is the **leaker** (RFC 7908 types 1-4).
   Links with an unknown relationship are skipped; sibling networks (CAIDA AS2Org) count as one;
   paths with private or reserved ASNs are ignored; only paths with a European network are checked.
2. **Group.** Leaked routes of one leaker form an **incident** (joined if within 15 minutes). It
   ends when every observation point has a clean route or a withdrawal.
3. **Sustained or brief.** Incidents shorter than the cut-off are *brief*. The cut-off is fitted
   from the data (Gaussian mixture on log duration, Otsu as a check); the live map uses a
   provisional 120 s until a week of data is available.
4. **Score** (0-100, per European country) = weighted geometric mean of:
   - *spread*: observation points that saw it / all observation points;
   - *duration*: log scale from the cut-off (0) to 24 hours (1);
   - *dependency*: 1 - prod(1 - H) over the affected origin networks, H = IIJ IHR AS hegemony
     for that country.

   One weak part keeps the score low. The full run adds a 95% bootstrap interval.
5. **Second opinion.** Where networks publish ASPA records, the path is also checked with ASPA
   (confirmed / contradicted / cannot tell).

## The analysis pipeline (offline)

```bash
python -m leakradar.cli replay samples/demo_updates.jsonl --rels samples/rels_demo.txt \
    --countries samples/delegated_demo.txt --out out/events.jsonl          # 1-2: events
python -m leakradar.cli cutoff samples/many_events.jsonl --out out/cutoff.json   # 3: cut-off
python -m leakradar.cli score out/events.jsonl --hegemony samples/hegemony_demo.csv \
    --cutoff out/cutoff.json --out out/scored.jsonl                        # 4: score per region
python -m leakradar.cli aspa out/events.jsonl --aspa samples/aspa_demo.json \
    --rels samples/rels_demo.txt --scored out/scored.jsonl                 # 5: ASPA
python -m leakradar.cli validate out/scored.jsonl --incidents eval/incidents.json  # 6: incidents
```

Swap the `samples/` files for the real ones in `data/` (and `data/live/events_*.jsonl`) to run
it on collected data. On the synthetic demo the same leak scores about 63 for France and 20 for
Germany, and the 2-second artefact scores 0 and is flagged brief.

**Past incidents** are replayed from the RIPE archive with one command (several GB, resumable):

```bash
bash scripts/past_leaks.sh                       # Safe Host 2019, Verizon/DQE 2019, Cloudflare 2026
bash scripts/past_leaks.sh cloudflare-2026-01    # only one (ids in eval/incidents.json)
```

It answers two questions per leak: is it found, and does the baseline filter hide it? The result is
`out/past/report.md`. Reference data of the time goes to `data/past/`, never to `data/`, because the
other scripts use the newest file they find there. Treat the result as a check of the method, not as
ground truth.

## Repository layout

| Path | Role |
|---|---|
| `leakradar/model.py` | `RouteObs` record, prepend compression, reserved-ASN filter |
| `leakradar/mrt.py`, `pastleaks.py` | Archive file reader (MRT); test on documented past leaks |
| `leakradar/sources.py` | RIS Live client, archive reader (pybgpstream), JSON-lines replay (also `.gz`) |
| `leakradar/reference.py` | CAIDA relationships and AS2Org, RIR country files, the European country list |
| `leakradar/detect.py` | Valley-free check: finds the leaker and the RFC 7908 type (1-4) |
| `leakradar/events.py` | Incident builder: start, end, duration, observation points, spread |
| `leakradar/cutoff.py` | Brief-vs-sustained cut-off (Gaussian mixture, Otsu, bootstrap) |
| `leakradar/hegemony.py`, `severity.py` | Dependency per country and the 0-100 score with its interval |
| `leakradar/aspa.py`, `validate.py` | ASPA verification; validation against `eval/incidents.json` |
| `leakradar/activity.py` | Live announcement counts per AS link, for the map's background layer |
| `leakradar/cli.py` | `replay`, `live`, `archive`, `cutoff`, `score`, `aspa`, `validate`; live snapshots |
| `map/live_server.py` | Scores the newest snapshot and serves it to the map app |
| `map/place.py` | PeeringDB home city per network (display only) |
| `map/app/` | The 2D map (MapLibre) and 3D globe (Three.js) app; `build_data.py` makes an archive bundle |
| `map/*.py` | Earlier single-file map builds, see [`map/README.md`](map/README.md) |
| `scripts/` | Data fetchers, `collect_live.sh`, `live_map.sh`, `replay_live.sh`, demo data |
| `docs/decisions.md` | Every method choice, with the reason and the alternatives |
| `tests/` | Python tests (pytest) and map tests (`tests/js`, Node) |

## Definitions

- **Observation point:** one (collector, peer) BGP session.
- **Leaked route:** one observation point's current path for a prefix, flagged by the
  valley-free check.
- **Route ends:** that point announces a clean path for the prefix, or withdraws it.
- **Incident (event):** all leaked routes of one leaker AS; a new leaked route joins the leaker's
  open incident if it arrives within `--join-window` seconds (default 900) of the last activity.
- **Incident closes:** when all its leaked routes have ended. Duration = close - start.
- **Spread:** observation points that saw the incident / all observation points.
- **Europe:** an AS path containing at least one AS registered in a country listed in
  `reference.EUROPE` (registration country, not where the network operates).

## Known limits

1. **Relationships are CAIDA inferences.** A CoNEXT 2025 poster (Farina, Trevisan, Bartoli)
   found CAIDA matched networks' own ASPA records for only 22 of 124 ASes, so some suspected
   leaks are inference errors.
2. **No baseline filter yet.** Routes that look leaked all the time (for example AS6939,
   Hurricane Electric, flagged for whole sessions) are scored like new leaks and rise to the top.
3. **IPv6.** Both IPv4 and IPv6 are collected, but CAIDA infers relationships mostly from IPv4,
   and IPv6 relationships can differ, which adds false alarms.
4. **ASPA coverage is small** (4,671 records on 17 Dec), so most incidents get "cannot tell".
5. **A session that drops without a withdrawal** leaves its route "open"; open incidents show a
   running duration.
6. **Map positions are approximate:** PeeringDB home city in the registration country, else the
   country. They are for display only and do not affect scores.
7. **Collection gaps** (Mac asleep, Terminal closed) are logged in `docs/decisions.md` and must be
   treated as missing time, not quiet time.

## Data sources

RIPE RIS Live and RIS archives; CAIDA AS Relationships (serial-2), AS-to-Organisation and
PeeringDB snapshots; PeeringDB API; IIJ Internet Health Report AS hegemony (ihr.live); ASPA
records via rpki-client; RIR delegated-extended files; Natural Earth. Map libraries: MapLibre GL
JS and Three.js (licences in `map/app/vendor/`).

| Reference file in use | Date |
|---|---|
| CAIDA relationships and AS2Org | 1 Dec 2026 |
| IHR hegemony (49 countries, 2,232 rows) | 15 Dec 2026 |
| ASPA records (4,671) | 17 Dec 2026 |
| PeeringDB | 17 Dec 2026 |

## Who owns what (from the proposal's roles)

| Role | Modules | Next task |
|---|---|---|
| Persistence | `events.py`, `cutoff.py` | Fit the cut-off on 7+ days (GMM vs Otsu); tune `--join-window` |
| Spread and regional dependency | `events.py`, `hegemony.py`, `severity.py` | Refresh the IHR table near the end of the collection; score the week |
| ASPA and validation | `aspa.py`, `validate.py`, `eval/incidents.json` | Run `scripts/past_leaks.sh`; extend the list to 10+ |

Everyone reviews `detect.py` and `aspa.py`: they decide what counts as a leak.

## Next steps

1. Baseline filter: learn which suspected routes are always present (first 24 h) and stop scoring them.
2. Collect 7+ days without gaps, or take the analysis week from RIS archives.
3. Run cut-off, scoring and validation on the week; report the ranking with intervals.
4. Compare with Cloudflare Radar's route-leak events (Phase 4).
