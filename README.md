<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/leakradar-logo-dark.png">
    <img src="docs/brand/leakradar-logo-light.png" alt="LeakRadar: measuring the impact of route leaks across Europe" width="560">
  </picture>
</p>

# Leak severity prototype (CS 5, Hackathon 1)

Prototype for *Measuring the impact of BGP route leaks on European networks*.
Version 0.2 covers objectives 1-5 of the proposal (6 has its harness): collect BGP messages that involve European
networks, flag leaked routes, and group them into **events with a start, an end, a duration
and the number of observation points** that saw them.

The map and the comparison with public tools come in later phases.

## Quick start (2 minutes, no internet needed)

```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/make_demo_data.py                         # synthetic demo data into samples/
python -m pytest -q                                      # 44 tests should pass
python -m leakradar.cli replay samples/demo_updates.jsonl \
    --rels samples/rels_demo.txt --countries samples/delegated_demo.txt
```

The demo data is **synthetic** (invented ASNs and prefixes). It contains one 2-hour leak
seen by two observation points and one 2-second artefact seen by one, which is exactly the
distinction the project is about.

## Real data

```bash
bash scripts/fetch_reference.sh            # CAIDA relationships + RIR country files into data/
python -m leakradar.cli live \
    --rels data/*.as-rel2.txt.bz2 \
    --countries "data/delegated-*-extended-latest" \
    --collectors rrc00,rrc03,rrc12,rrc21 \
    --save data/raw_$(date +%Y%m%d).jsonl --out data/events.jsonl --minutes 30
```

- `--save` keeps every raw message so you can **replay the same session later** with the
  `replay` command (do this before the hackathon so the demo does not depend on Wi-Fi).
- `rrc21` is the RIS collector at France-IX Paris; `rrc00` is RIPE's multihop collector.
- Press Ctrl-C to stop early; the summary prints either way.

Past incidents (needs `pybgpstream`, which needs CAIDA's libBGPStream library; follow
CAIDA's install guide or use their Docker image):

```bash
bash scripts/fetch_reference.sh 201906     # relationships from the month of the incident
python -m leakradar.cli archive --start "2019-06-06 08:00:00" --end "2019-06-06 14:00:00" \
    --collectors rrc00,rrc03,rrc12,rrc21 --rels data/20190601.as-rel2.txt.bz2 \
    --countries "data/delegated-*-extended-latest"
```

For 6 June 2019 the leaker should be AS21217 (Safe Host), with China Telecom (AS4134)
propagating. Treat the result as a check of the pipeline, not as ground truth yet.

## What the code does

| File | Role |
|---|---|
| `leakradar/model.py` | `RouteObs` record, prepend compression, reserved-ASN filter |
| `leakradar/sources.py` | RIS Live client, archive reader (pybgpstream), JSON-lines replay |
| `leakradar/reference.py` | CAIDA relationships, RIR country files, the European country list |
| `leakradar/detect.py` | Valley-free check: finds the leaker and the RFC 7908 type (1-4) |
| `leakradar/events.py` | Event builder: start, end, duration, observation points, spread |
| `leakradar/cli.py` | `replay`, `live`, `archive`, plus the summary and duration histogram |

## Definitions used (copy into docs/decisions.md)

- **Observation point:** one (collector, peer) BGP session.
- **Leaked route:** one observation point's current path for a prefix, flagged by the
  valley-free check.
- **Route ends:** that point announces a clean path for the prefix, or withdraws it.
- **Event:** all leaked routes of one leaker AS; a new leaked route joins the leaker's open
  event if it arrives within `--join-window` seconds (default 900) of the last activity.
- **Event closes:** when all its leaked routes have ended. Duration = close - start.
- **Spread (first version):** observation points that saw the event / all points seen.
- **Europe:** an AS path containing at least one AS registered in a country listed in
  `reference.EUROPE` (registration country, not where the network operates).

## Known limits (say these out loud at the hackathon)

1. Relationships are CAIDA *inferences*. A CoNEXT 2025 poster (Farina, Trevisan, Bartoli)
   found CAIDA matched networks' own ASPA records for only 22 of 124 ASes, so some flagged
   leaks will be inference errors. Measuring that is part of the project.
2. Sibling ASes (same organisation) are not loaded yet, so they can look like leaks.
   Next step: CAIDA AS-to-organisation dataset.
3. A route whose session drops without a withdrawal stays "open"; open events show a running
   duration.
4. Live mode was written against the RIS Live message format but tested here only on saved
   and synthetic messages. Run it once before the hackathon.

## Phase 2 (13 Nov - 4 Dec): severity score, cut-off, ASPA

### The full pipeline

```bash
python scripts/make_demo_data.py
python -m leakradar.cli replay samples/demo_updates.jsonl --rels samples/rels_demo.txt \
    --countries samples/delegated_demo.txt --out out/events.jsonl          # 1-2: events
python -m leakradar.cli cutoff samples/many_events.jsonl --out out/cutoff.json   # 3: cut-off
python -m leakradar.cli score out/events.jsonl --hegemony samples/hegemony_demo.csv \
    --cutoff out/cutoff.json --out out/scored.jsonl                        # 4: score per region
python -m leakradar.cli aspa out/events.jsonl --aspa samples/aspa_demo.json \
    --rels samples/rels_demo.txt --scored out/scored.jsonl                 # 5: ASPA
python -m leakradar.cli validate out/scored.jsonl --incidents eval/incidents.json  # 6: incidents
```

On the synthetic demo the same leak scores about 63 for France and 20 for Germany, and the
2-second artefact scores 0 and is flagged brief. (Its confidence interval is wide because the
demo has only 3 observation points; real RIS data has hundreds.) All demo data is synthetic.

### Who owns what (from the proposal's roles)

| Role | Modules | Tests | Next real-data task |
|---|---|---|---|
| Persistence | `events.py`, `cutoff.py` | `test_events.py`, cut-off tests | Collect 7+ days of real events; run `cutoff`; compare GMM vs Otsu; tune `--join-window` |
| Spread and regional dependency | `events.py` (spread, accepting ASes), `hegemony.py`, `severity.py` | dependency and score tests | Produce the real `region,asn,hege` table from IHR AS Hegemony for every European country; document how |
| ASPA and validation | `aspa.py`, `validate.py`, `eval/incidents.json` | `test_aspa.py` (IETF examples), validation tests | Run `rpki-client -j` for live ASPA; replay the three incidents with `archive`; extend the incident list to 10+ |

Everyone reviews `detect.py` and `aspa.py`: they decide what counts as a leak.

### Real data each owner must fetch

- **CAIDA AS-to-organisation** (siblings): pass with `--org` to `replay/live/archive`. Check the
  first lines of the file you download match what `load_as2org` expects.
- **AS Hegemony per country** (IHR, Internet Initiative Japan): turn it into
  `region,asn,hege` rows (0..1, "how much this region's networks depend on this AS") for the
  analysis date. Write the method in `docs/decisions.md`.
- **ASPA records**: `rpki-client -j` writes a file named `json` including `aspas`. For past
  incidents use the RIPE NCC RPKI archive (expect almost no ASPA before 2023).

### Design choices to defend in the thesis (all in `docs/decisions.md`)

- Cut-off from data: Gaussian mixture on log10(duration), with Otsu's method as a cross-check
  and a bootstrap 95% interval. If the two disagree a lot, report that.
- Fixed transforms to 0..1 (not ranks), so scores compare across weeks.
- Weighted **geometric** mean: an event needs all three measures to score high.
- Dependency D_r = 1 - prod(1 - H_r(origin)) over affected origins: bounded, per region.
- Confidence interval: binomial resample for spread, span resample for duration.
- ASPA verdict at collectors: downstream when the relationship is unknown (never invents
  an Invalid); both verdicts stored.

### Still to build (Phase 3, 5-17 Dec)

- PostgreSQL storage, FastAPI, and the MapLibre map shading each region by score.
- Replays of the documented incidents and the first ranking results.
- Comparison against Cloudflare Radar leak events (Phase 4).
