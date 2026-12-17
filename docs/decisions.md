# Decisions log

One entry per design choice: date, decision, why, alternatives considered. This file becomes
the Methodology chapter of the thesis.

| Date | Decision | Why | Alternatives |
|---|---|---|---|
| 2026-11-11 | An observation point is one (collector, peer) session | Matches how spread is measured in the proposal | Count peer ASNs only |
| 2026-11-11 | Event join window 900 s (to be tuned on real data) | Keeps one incident in one event without merging separate ones | 300 s, 3600 s |
| 2026-11-11 | Europe = AS registered in a listed European country | Simple, reproducible, public data | PeeringDB presence; RIPE region |
| 2026-11-12 | Cut-off = 2-component Gaussian mixture on log10(duration); Otsu as cross-check; bootstrap 95% CI | Derived from data, as the proposal requires; two methods expose a weak split | Fixed threshold (e.g. 5 min), percentile |
| 2026-11-12 | Components mapped to 0..1 by fixed transforms | Scores comparable across datasets and weeks | Percentile rank within dataset |
| 2026-11-12 | Severity = 100 x weighted geometric mean of spread, duration, dependency (1/3 each) | High only if all three are high | Weighted sum (one large component dominates) |
| 2026-11-12 | Dependency D_r = 1 - prod(1 - H_r(origin)) over affected origins | Bounded 0..1; one central origin is enough | Sum (unbounded), max (ignores many medium origins) |
| 2026-11-12 | Score CI: binomial resample of spread + resample of point spans for duration | Avoids the downward bias of resampling unique points | Point resample for both |
| 2026-11-12 | ASPA at collectors: downstream if relationship unknown, store both | Never manufactures an Invalid from a guess | Upstream (stricter) |
| 2026-12-17 | Dependency table from IHR country AS hegemony: IPv4, weightscheme "eyeball", transitonly false, one UTC day (2 days back: IHR lags), mean of that day's 00:00-00:59 UTC bins per AS; Kosovo (XK) has no IHR data, drop H < 0.001; raw API answers kept in data/ihr/<date>/ (scripts/fetch_hegemony.py) | Eyeball weighting measures dependency of a country's users, which is what a leak harms; keeping access networks matters because leaked prefixes are often theirs | weightscheme "as" (every network equal); transit only; a week's average |
| 2026-12-17 | Siblings from the newest CAIDA AS2Org file (jsonl), passed with --org | Two networks of one company exchanging routes is not a leak | PeeringDB organisations |
| 2026-12-17 | ASPA records from rpki-client JSON: a local `rpki-client -j` run when installed, else the output rpki-client's authors publish (console.rpki-client.org/vrps.json); source and time saved in data/rpki/source.json | Same validator and format either way; the download avoids a 10-30 min full RPKI validation on a laptop | Routinator, Cloudflare's rpki.json |
| 2026-12-17 | Live collection: one raw file per UTC day, appended (scripts/collect_live.sh), collectors rrc00, rrc03, rrc12, rrc21 | Restarts never lose data; daily files are easy to replay and to count days | One big file; more collectors (more data per day) |
